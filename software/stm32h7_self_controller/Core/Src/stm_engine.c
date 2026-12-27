#include "stm_engine.h"
#include "board_pins.h"
#include "drv_ad5761.h"
#include "drv_adc.h"
#include "drv_stepper.h"
#include "dwt_delay.h"
#include "proto_usb.h"
#include "crosstalk.h"
#include "pa4_saw.h"

#include <math.h>
#include <string.h>

enum {
    STATE_IDLE, STATE_MOTOR, STATE_WAVE, STATE_APPROACH, STATE_CC, STATE_SCAN, STATE_IV, STATE_FAULT,
};
enum { WAVE_OFF, WAVE_SAW, WAVE_TRIANGLE, WAVE_SINE };
enum { TEST_ADC = 1, TEST_DAC = 2, TEST_MOTOR = 4, TEST_ALL = 7 };
enum {
    CTRL_FLAG_BASELINE_CHECK = 1u << 0,
    CTRL_FLAG_POLARITY_CHECK = 1u << 1,
    CTRL_FLAG_LOSS_RETRACT   = 1u << 2,
    CTRL_FLAG_DAC_ALERT      = 1u << 3,
    CTRL_FLAGS_ALL           = 0x0Fu,
    ADC_DAC_ALERT_BIT        = 0x80u,
};
enum {
    SAMPLE_PERIOD_US = 1000, SETTLE_US = 100, APPROACH_STEP_US = 1500,
    ANALOG_SETTLE_US = 2500, /* initial 5 RC estimate, verify on bench */ APPROACH_MOTOR_SETTLE_US = 20000,
    Z_COARSE_STEP = 100, Z_FINE_STEP = 10,
    BASELINE_SAMPLES = 41, LOCK_SAMPLES = 12, FINE_SAMPLES = 3,
    MAX_LOCK_SAMPLES = 64, TARGET_CONFIRM = 5,
    DEFAULT_HOLD_MS = 15, MAX_LIMIT_PA = 5000,
    SCAN_CHUNK_SIZE = 64, IV_CHUNK_SIZE = 32,
    ASYNC_TX_RESERVE = 8,
};

/* Unified runtime control config (replaces compile-time STM_LAB split). */
static struct {
    int8_t z_polarity; /* +1: Z increasing approaches sample; -1: Z decreasing approaches sample */
    uint16_t z_min, z_max;
    uint8_t flags;
} ctrl = { 1, 10000, 50000, CTRL_FLAG_BASELINE_CHECK | CTRL_FLAG_POLARITY_CHECK | CTRL_FLAG_LOSS_RETRACT };

static bool dac_power_alert(void)
{
    return (ctrl.flags & CTRL_FLAG_DAC_ALERT) && ad5761_alert_active();
}

static uint16_t z_retract_code(void)
{
    return ctrl.z_polarity > 0 ? ctrl.z_min : ctrl.z_max;
}

static uint16_t z_extend_code(void)
{
    return ctrl.z_polarity > 0 ? ctrl.z_max : ctrl.z_min;
}

static bool z_at_extend(uint16_t z)
{
    return z == z_extend_code();
}

static uint16_t z_step_toward_extend(uint16_t z, uint16_t step)
{
    if (ctrl.z_polarity > 0) {
        uint32_t next = (uint32_t)z + step;
        return (uint16_t)(next < ctrl.z_max ? next : ctrl.z_max);
    }
    return z > ctrl.z_min + step ? (uint16_t)(z - step) : ctrl.z_min;
}

static enum { OP_NONE, OP_APPROACH, OP_SCAN, OP_IV } operation;
static bool adc_ok, operation_fault;
static ads8685_sample_t adc;
static uint16_t last_conversion;
static uint32_t measured_q16;
enum { IDLE_WINDOW = 20 };
static struct {
    uint32_t at;
    uint16_t codes[IDLE_WINDOW];
    uint8_t count, index;
    bool invalid;
} monitor;
static uint8_t event_seq;
static uint32_t led_at, sample_at;

static struct {
    bool enabled, pending, extended;
    uint16_t rate;
    uint32_t at;
    uint8_t packet[26];
} stream = { .rate = 25 }; /* Start only after CMD_SET_STREAM. */

static struct {
    uint8_t channel, mode;
    uint16_t frequency;
    int16_t amplitude, offset;
    uint32_t at, phase;
} wave;

static struct {
    bool enabled;
    double kp, ki, kd, target_log, integral, last_error;
    uint16_t base;
    double proportional_offset;
    bool hold_first_update;
    uint32_t last_time;
    bool primed;
} pid;

static struct {
    enum { APPROACH_RETRACT, APPROACH_MOVE, APPROACH_WAIT, APPROACH_SET_Z, APPROACH_SAMPLE,
           APPROACH_CONFIRM, APPROACH_BASELINE, APPROACH_SETTLE, APPROACH_QUIET } stage;
    uint16_t interval, batch_remaining, z;
    uint8_t confirm_count, fine_count, baseline_count;
    int8_t direction;
    bool fine, positive;
    uint16_t hold_ms, baseline, mean, span, sigma, peak, core_span, values[BASELINE_SAMPLES];
    uint16_t fine_threshold;
    uint8_t excursions, recent, hit_run, search_groups, lock_samples, samples, opposite_run;
    double sample_sum, confirm_sum;
    uint32_t total, sum, watch_at;
    int32_t origin;
    uint32_t remaining, at;
} approach;

/* EVT_APPROACH_STATUS stage / reason values. Never infer motion from a command ACK. */
enum { TRACE_IDLE, TRACE_BASE, TRACE_COARSE, TRACE_FINE, TRACE_VERIFY,
       TRACE_RETRACT, TRACE_MOVE, TRACE_WAIT, TRACE_PID, TRACE_END };
enum { RESULT_NONE, RESULT_STOP, RESULT_BUDGET, RESULT_ADC, RESULT_BASE,
       RESULT_LIMIT, RESULT_MOVE, RESULT_UNSTABLE, RESULT_PRESTEP, RESULT_LOST,
       RESULT_OFFSET, RESULT_NOISE, RESULT_BASE_TARGET, RESULT_BURST, RESULT_POWER };
static struct {
    uint16_t limit, target;
    uint8_t reason;
    bool low, report;
    uint32_t low_since;
} guard;

/* H2_AGND_20261219_R01-R03. Only the measured ADC path is corrected.
   DAC codes and protocol target magnitudes retain their nominal midpoint. */
static const struct {
    uint32_t fs_pa;
    double zero_uv, rms_uv;
} calibration[] = {
    {122880, -532.416666666, 202.061688196},
    {102400, -443.923611111, 176.207469047},
    {61440,  -406.145833333, 116.686405174},
    {51200,  -307.899305556,  96.771705646},
};

static unsigned adc_group(void)
{
    return (adc.flags >> 3) & 3u;
}

static double counts_per_uv(void)
{
    return 32768.0 / (100.0 * calibration[adc_group()].fs_pa);
}

static double adc_delta(double code)
{
    return code - 32768.0 - calibration[adc_group()].zero_uv * counts_per_uv();
}

static double measured_delta(void)
{
    return adc_delta((double)measured_q16 / 65536.0);
}

static double noise_counts(void)
{
    return calibration[adc_group()].rms_uv * counts_per_uv();
}

static uint16_t limit_codes(uint16_t pa)
{
    /* ADC positive full scale in pA, 100 Mohm. Round down for protection. */
    if (!pa || pa > MAX_LIMIT_PA) return 0;
    return (uint16_t)(((uint32_t)pa * 32768u) / calibration[adc_group()].fs_pa);
}

static struct {
    enum { SCAN_POSITION, SCAN_SET, SCAN_SAMPLE, SCAN_SEND_Z, SCAN_SEND_ADC, SCAN_RETRACE, SCAN_END } stage;
    uint16_t x0, x1, nx, y0, y1, ny, samples, row, col, offset, taken;
    uint64_t adc_sum;
    uint32_t z_sum, at;
    uint8_t count;
    uint16_t z[SCAN_CHUNK_SIZE], raw[SCAN_CHUNK_SIZE];
} scan;

static struct {
    enum { IV_SET, IV_SAMPLE, IV_SEND, IV_END } stage;
    uint16_t bias, end, increment, samples, taken, original_bias;
    uint64_t sum;
    uint32_t at, offset;
    bool finished;
    uint8_t count;
    uint8_t packet[3 + 4 * IV_CHUNK_SIZE];
} iv;

static struct {
    enum { MAINT_NONE, MAINT_RESET, MAINT_TEST_ADC, MAINT_TEST_DAC,
           MAINT_TEST_MOTOR, MAINT_TEST_OUT, MAINT_RESET_ACK } stage;
    uint8_t mask, seq, report[11];
    int32_t motor_origin;
    uint8_t motor_leg;
    bool cancelled, ack_reset, publish_test;
} maintenance;

static bool send_event(uint8_t type, const uint8_t *data, uint8_t length)
{
    if (proto_tx_free() <= ASYNC_TX_RESERVE || !proto_send(type, event_seq, data, length)) {
        return false;
    }
    ++event_seq;
    return true;
}

static void send_ack(uint8_t type, uint8_t seq, proto_error_t error)
{
    uint8_t data[] = {type, (uint8_t)error};
    proto_send(EVT_ACK, seq, data, sizeof(data));
}

static void stop_motion(void)
{
    stream.pending = false;
    if ((operation == OP_APPROACH || pid.enabled) && !guard.reason) guard.reason = RESULT_STOP;
    pa4_saw_stop();
    xtalk_cancel_tx();
    stepper_stop();
    if (operation == OP_IV) ad5761_write(DAC_BIAS, iv.original_bias);
    wave.mode = WAVE_OFF;
    pid.enabled = false;
    operation = OP_NONE;
    if (maintenance.stage >= MAINT_TEST_ADC && maintenance.stage <= MAINT_TEST_MOTOR) {
        maintenance.cancelled = true;
    }
}

static uint8_t system_state(void)
{
    if (operation == OP_APPROACH) return STATE_APPROACH;
    if (operation == OP_SCAN) return STATE_SCAN;
    if (operation == OP_IV) return STATE_IV;
    if (pid.enabled) return STATE_CC;
    if (stepper_running()) return STATE_MOTOR;
    if (wave.mode != WAVE_OFF) return STATE_WAVE;
    return adc_ok && !operation_fault ? STATE_IDLE : STATE_FAULT;
}

static bool accept_adc(ads8685_sample_t sample)
{
    adc = sample;
    last_conversion = adc.raw;
    measured_q16 = (uint32_t)adc.raw << 16;
    /* Rail codes do not establish a finite control error. Keep the original
       code for diagnostics, but do not use it for motion, averaging or PID. */
    return (adc.flags & (ADC_RVS_OK | ADC_AVDD_LOW | ADC_AVDD_HIGH | ADC_RANGE_ERROR)) == ADC_RVS_OK &&
           adc.raw != 0 && adc.raw != UINT16_MAX;
}

static bool sample_adc(void)
{
    return accept_adc(drv_adc_read());
}

static uint32_t center_distance(uint16_t raw)
{
    return raw >= 32768u ? (uint32_t)(raw - 32768u) : (uint32_t)(32768u - raw);
}

/* X-Z, -X-Z, Y-Z and -Y-Z must all stay strictly inside the +/-15 V
   supply rails. This necessary check cannot guarantee linearity under load.
   All four DACs use the +/-10 V range (32768 codes per 10 V). */
static bool inside_rails(uint16_t x, uint16_t y, uint16_t z)
{
    uint32_t dx = center_distance(x), dy = center_distance(y);
    return (dx > dy ? dx : dy) + center_distance(z) < 49152u;
}

static bool channel_inside_rails(uint8_t channel, uint16_t value)
{
    return inside_rails(channel == DAC_X ? value : ad5761_code(DAC_X),
                        channel == DAC_Y ? value : ad5761_code(DAC_Y),
                        channel == DAC_Z ? value : ad5761_code(DAC_Z));
}

static bool feedback_inside_rails(void)
{
    return channel_inside_rails(DAC_Z, ctrl.z_min) && channel_inside_rails(DAC_Z, ctrl.z_max);
}

/* The absolute trip runs before discarding filter extrema, independent of PID. */
static bool guard_sample(bool valid)
{
    if (!valid) {
        guard.reason = RESULT_ADC;
        return false;
    }
    if (guard.limit && (center_distance(adc.raw) >= guard.limit ||
                        fabs(adc_delta(adc.raw)) >= guard.limit)) {
        guard.reason = RESULT_LIMIT;
        return false;
    }
    return true;
}

static bool control_read(void)
{
    return guard_sample(sample_adc());
}

/* One conversion group per control tick. No cross-pixel or cross-bias history.
   Check each conversion before rejection. Retain half codes until export. */
static bool acquire_group(bool guarded, bool consecutive)
{
    uint32_t sum = 0;
    uint16_t lo = UINT16_MAX, hi = 0;
    for (unsigned i = 0; i < 4; ++i) {
        bool valid = (!consecutive || i == 0) ? sample_adc() : accept_adc(ads8685_read_next());
        if (!(guarded ? guard_sample(valid) : valid)) return false;
        if (adc.raw < lo) lo = adc.raw;
        if (adc.raw > hi) hi = adc.raw;
        sum += adc.raw;
    }
    uint32_t middle = sum - lo - hi;
    measured_q16 = middle << 15;
    adc.raw = (uint16_t)((middle + 1u) / 2u);
    return true;
}

static bool sample_adc_filtered(uint16_t *out_raw)
{
    /* Keep the original four independent reads during approach so that
       the shorter pipelined burst does not accelerate Z motion. */
    if (!acquire_group(true, false)) return false;
    *out_raw = adc.raw;
    return true;
}

static uint16_t point_mean(uint64_t sum, uint16_t count)
{
    return (uint16_t)((sum + ((uint64_t)count << 15)) / ((uint64_t)count << 16));
}

static void control_fault(void)
{
    bool retract = operation == OP_APPROACH || pid.enabled;
    if (retract && !guard.reason) guard.reason = RESULT_ADC;
    stop_motion();
    uint16_t safe_z = z_retract_code();
    if (retract && channel_inside_rails(DAC_Z, safe_z)) ad5761_write(DAC_Z, safe_z);
    operation_fault = true;
}

static void approach_abort(uint8_t reason)
{
    guard.reason = reason;
    control_fault();
}

static double log_current(double magnitude)
{
    /* Use the reference controller's 19-bit log scale on centered ADC codes. */
    const double log_scale = 524287.0 / log(32769.0);
    return round(log(fmax(1.0, magnitude) + 1.0) * log_scale);
}

static double clamp(double value, double low, double high)
{
    return fmin(fmax(value, low), high);
}

static void pid_update(uint32_t now)
{
    /* Integral clamping can stall before the extend rail. Stop on sustained loss when enabled. */
    double magnitude = fabs(measured_delta());
    bool low = (ctrl.flags & CTRL_FLAG_LOSS_RETRACT) &&
               2.0 * fmin(magnitude, center_distance(adc.raw)) < guard.target;
    if (low && !guard.low) guard.low_since = now;
    guard.low = low;
    if (low && (uint32_t)(now - guard.low_since) >= 500000u) {
        approach_abort(RESULT_LOST);
        return;
    }
    /* z_polarity = +1: current < target -> increase Z; z_polarity = -1: current < target -> decrease Z. */
    double error = (double)ctrl.z_polarity * (pid.target_log - log_current(round(magnitude)));
    if (pid.hold_first_update) {
        /* Keep the approach Z on the first feedback update even with nonzero error. */
        pid.proportional_offset = pid.kp * error;
        pid.hold_first_update = false;
    }
    double proportional = pid.kp * error - pid.proportional_offset;
    double derivative = 0;
    if (pid.primed) {
        /* Ki and Kd are specified per nominal 1 ms feedback update. */
        double periods = (double)(now - pid.last_time) / SAMPLE_PERIOD_US;
        if (periods > 0) {
            derivative = pid.kd * (error - pid.last_error) / periods;
            double i = clamp(pid.integral + pid.ki * error * periods, -32768, 32768);
            double trial = pid.base + proportional + i + derivative;
            if ((trial >= ctrl.z_min || i > pid.integral) && (trial <= ctrl.z_max || i < pid.integral)) {
                pid.integral = i;
            }
        }
    }
    pid.last_time = now;
    pid.last_error = error;
    pid.primed = true;
    uint16_t z = (uint16_t)(clamp(pid.base + proportional + pid.integral + derivative, ctrl.z_min, ctrl.z_max) + 0.5);
    if (z != ad5761_code(DAC_Z)) {
        ad5761_write(DAC_Z, z);
    }
}

static void pid_poll(uint32_t now)
{
    if (pid.enabled && time_reached(now, sample_at)) {
        sample_at = now + SAMPLE_PERIOD_US;
        if (acquire_group(true, true)) {
            pid_update(now);
        } else {
            control_fault();
        }
    }
}

static void wave_poll(uint32_t now)
{
    if (wave.mode == WAVE_OFF || !time_reached(now, wave.at)) {
        return;
    }
    /* Phase units are 1/100000 of a cycle at the 1 kHz update rate. */
    uint32_t ticks = 1u + (now - wave.at) / SAMPLE_PERIOD_US;
    wave.at += ticks * SAMPLE_PERIOD_US;
    uint32_t phase_now = (uint32_t)((wave.phase + (uint64_t)wave.frequency * (ticks - 1)) % 100000u);
    float phase = phase_now * (1.0f / 100000.0f);
    float level;
    switch (wave.mode) {
    case WAVE_SAW: level = 2.0f * phase - 1.0f; break;
    case WAVE_TRIANGLE: level = 1.0f - 4.0f * fabsf(phase - 0.5f); break;
    default: level = sinf(6.283185307179586f * phase); break;
    }
    ad5761_write(wave.channel, ad5761_from_mv(wave.offset + wave.amplitude * level));
    wave.phase = (phase_now + wave.frequency) % 100000u;
}

static void approach_lock(void)
{
    pid.base = ad5761_code(DAC_Z);
    pid.integral = 0.0;
    pid.last_error = 0.0;
    pid.primed = false;
    pid.hold_first_update = true;
    pid.target_log = log_current(guard.target);
    if (pid.kp == 0.0 && pid.ki == 0.0 && pid.kd == 0.0) {
        pid.kp = 0.05;
        pid.ki = 0.02;
        pid.kd = 0.001;
    }
    pid.enabled = true;
    sample_at = micros_u32() + SAMPLE_PERIOD_US;
    operation = OP_NONE;
}

/* Fixed storage and bounded CPU time. No baseline subtraction in the control loop. */
static uint16_t median_sorted(const uint16_t *v, unsigned n)
{
    return (uint16_t)(((uint32_t)v[(n - 1) / 2] + v[n / 2] + 1u) / 2u);
}

/* Noise should delay a decision, not abort an approach. Require a short run
   before treating a hit as sustained. The absolute guard remains immediate. */
static bool approach_target_run(uint16_t filtered)
{
    if (center_distance(filtered) >= guard.target || fabs(adc_delta(filtered)) >= guard.target) {
        if (approach.hit_run < UINT8_MAX) ++approach.hit_run;
    } else {
        approach.hit_run = 0;
    }
    return approach.hit_run >= TARGET_CONFIRM;
}

/* Scale the averaging windows to the measured baseline noise. The search
   trigger and the stationary confirmation both aim for a 3 sigma margin
   against the target; clean setups keep one search group and 12 locks. */
static void set_search_parameters(void)
{
    double target = (double)guard.target;
    double sigma = fmax(noise_counts(), (double)approach.sigma);
    /* A MAD can collapse to zero on quantized or bimodal data. The central
       80% span still shows that noise and avoids under-averaging it. */
    double scale = fmax(sigma, (double)approach.core_span / 2.563);
    double required = 9.0 * scale * scale / (target * target);
    unsigned groups = (unsigned)ceil(required);
    unsigned lock = groups;
    if (groups < 1) groups = 1;
    if (groups > 8) groups = 8;
    if (lock < LOCK_SAMPLES) lock = LOCK_SAMPLES;
    if (lock > MAX_LOCK_SAMPLES) lock = MAX_LOCK_SAMPLES;
    double fine = 3.0 * scale / sqrt((double)groups);
    double floor = ceil(target / 5.0);
    double cap = ceil(target / 2.0);
    if (fine < floor) fine = floor;
    if (fine > cap) fine = cap;
    if (fine < 1.0) fine = 1.0;
    approach.fine_threshold = (uint16_t)ceil(fine);
    approach.search_groups = (uint8_t)groups;
    approach.lock_samples = (uint8_t)lock;
}

static void baseline_add(uint16_t filtered)
{
    unsigned n = ++approach.baseline_count;
    unsigned i = n - 1;
    while (i && approach.values[i - 1] > filtered) {
        approach.values[i] = approach.values[i - 1];
        --i;
    }
    approach.values[i] = filtered;
    approach.sum += filtered;
    approach.mean = (uint16_t)((approach.sum + n / 2) / n);
    approach.baseline = median_sorted(approach.values, n);
    approach.span = approach.values[n - 1] - approach.values[0];
    /* Also catch bimodal noise when the median absolute deviation is zero. */
    unsigned tail = n / 10;
    approach.core_span = approach.values[n - 1 - tail] - approach.values[tail];
    uint32_t mag = (uint32_t)ceil(fabs(adc_delta(filtered)));
    if (mag > approach.peak) approach.peak = (uint16_t)mag;
    if (mag * 5u >= guard.target) {
        ++approach.excursions;
        approach.recent = 5;
    } else if (approach.recent) {
        --approach.recent;
    }
    uint16_t deviations[BASELINE_SAMPLES];
    for (unsigned j = 0; j < n; ++j) {
        int d = (int)approach.values[j] - approach.baseline;
        uint16_t distance = (uint16_t)(d < 0 ? -d : d);
        i = j;
        while (i && deviations[i - 1] > distance) {
            deviations[i] = deviations[i - 1];
            --i;
        }
        deviations[i] = distance;
    }
    /* Gaussian-equivalent sigma = 1.4826 * MAD, in ADC counts. */
    approach.sigma = (uint16_t)((median_sorted(deviations, n) * 14826u + 5000u) / 10000u);
}

static void begin_baseline(void)
{
    approach.stage = APPROACH_BASELINE;
    approach.baseline_count = 0;
    approach.sum = 0;
    approach.baseline = approach.mean = approach.span = approach.sigma = approach.peak = 0;
    approach.core_span = approach.excursions = approach.recent = 0;
    approach.fine = false;
    approach.fine_count = approach.confirm_count = 0;
    approach.confirm_sum = approach.sample_sum = 0;
    approach.samples = approach.opposite_run = approach.hit_run = 0;
    approach.search_groups = 1;
    approach.lock_samples = LOCK_SAMPLES;
    approach.fine_threshold = (uint16_t)((guard.target + 4u) / 5u);
    approach.z = z_retract_code();
    ad5761_write(DAC_Z, approach.z);
    approach.at = micros_u32() + ANALOG_SETTLE_US;
}

static void approach_poll(uint32_t now)
{
    /* Monitor even while the coil is held or the motor is settling. */
    if ((approach.stage == APPROACH_WAIT || approach.stage == APPROACH_SETTLE) &&
        time_reached(now, approach.watch_at)) {
        if (!control_read()) { control_fault(); return; }
        if (approach_target_run(adc.raw)) {
            approach_abort(RESULT_PRESTEP);
            return;
        }
        approach.watch_at = micros_u32() + SAMPLE_PERIOD_US;
    }
    if (!time_reached(now, approach.at)) return;
    uint16_t filtered;
    switch (approach.stage) {
    case APPROACH_RETRACT:
        ad5761_write(DAC_Z, z_retract_code());
        approach.at = micros_u32() + ANALOG_SETTLE_US;
        approach.batch_remaining = approach.interval;
        approach.stage = APPROACH_MOVE;
        break;
    case APPROACH_MOVE:
        if (!sample_adc_filtered(&filtered)) { control_fault(); break; }
        if (approach_target_run(filtered)) {
            approach_abort(RESULT_PRESTEP);
            break;
        }
        if (!approach.remaining) {
            /* The final sweep retracted and passed the same ADC checks as a step.
               No contact found is a completed search, not an ADC failure. */
            guard.reason = RESULT_BUDGET;
            stop_motion();
            break;
        }
        if (!stepper_move(approach.direction, approach.hold_ms * 1000u)) {
            approach_abort(RESULT_MOVE);
            break;
        }
        --approach.remaining;
        --approach.batch_remaining;
        approach.at = approach.watch_at = micros_u32();
        approach.stage = APPROACH_WAIT;
        break;
    case APPROACH_WAIT:
        if (stepper_running()) break;
        approach.stage = APPROACH_SETTLE;
        approach.at = micros_u32() + APPROACH_MOTOR_SETTLE_US;
        break;
    case APPROACH_SETTLE:
        if (approach.batch_remaining && approach.remaining) {
            approach.stage = APPROACH_MOVE;
        } else {
            begin_baseline();
        }
        break;
    case APPROACH_BASELINE:
        if (!sample_adc_filtered(&filtered)) { control_fault(); break; }
        baseline_add(filtered);
        approach.at = micros_u32() + ANALOG_SETTLE_US;
        /* Keep noise statistics and adaptive averaging regardless of check flags. */
        if ((ctrl.flags & CTRL_FLAG_BASELINE_CHECK) && approach_target_run(filtered)) {
            approach_abort(RESULT_BASE_TARGET);
            break;
        }
        if (approach.baseline_count < BASELINE_SAMPLES) break;
        if ((ctrl.flags & CTRL_FLAG_BASELINE_CHECK) &&
            (center_distance(approach.baseline) * 2u >= guard.target ||
             center_distance(approach.mean) * 2u >= guard.target ||
             fabs(adc_delta(approach.baseline)) * 2 >= guard.target ||
             fabs(adc_delta(approach.mean)) * 2 >= guard.target)) {
            approach_abort(RESULT_OFFSET);
            break;
        }
        set_search_parameters();
        approach.samples = approach.sample_sum = 0;
        approach.hit_run = 0;
        approach.stage = approach.recent ? APPROACH_QUIET : APPROACH_SET_Z;
        break;
    case APPROACH_QUIET:
        if (!sample_adc_filtered(&filtered)) { control_fault(); break; }
        approach.at = micros_u32() + ANALOG_SETTLE_US;
        if ((ctrl.flags & CTRL_FLAG_BASELINE_CHECK) && approach_target_run(filtered)) {
            approach_abort(RESULT_BASE_TARGET);
            break;
        }
        if (--approach.recent == 0) {
            approach.hit_run = 0;
            approach.stage = APPROACH_SET_Z;
        }
        break;
    case APPROACH_SET_Z:
        approach.samples = 0;
        approach.sample_sum = 0;
        ad5761_write(DAC_Z, approach.z);
        approach.at = micros_u32() + ANALOG_SETTLE_US;
        approach.stage = APPROACH_SAMPLE;
        break;
    case APPROACH_SAMPLE: {
        if (!sample_adc_filtered(&filtered)) { control_fault(); break; }
        approach.sample_sum += measured_delta();
        ++approach.samples;
        approach.at = micros_u32() + SAMPLE_PERIOD_US;
        if (approach.samples < approach.search_groups) break;
        unsigned n = approach.samples;
        double average = approach.sample_sum / n;
        double magnitude = fabs(average);
        approach.samples = 0;
        approach.sample_sum = 0;
        if (magnitude >= guard.target) {
            approach.positive = average >= 0;
            approach.confirm_count = 0;
            approach.confirm_sum = 0;
            approach.opposite_run = 0;
            approach.fine_count = 0;
            approach.at = micros_u32() + ANALOG_SETTLE_US;
            approach.stage = APPROACH_CONFIRM;
            break;
        }
        if (!approach.fine && magnitude >= approach.fine_threshold) {
            if (++approach.fine_count >= FINE_SAMPLES) approach.fine = true;
        } else if (!approach.fine) {
            approach.fine_count = 0;
        }
        approach.at = now;
        if (z_at_extend(approach.z)) {
            approach.stage = APPROACH_RETRACT;
        } else {
            approach.z = z_step_toward_extend(approach.z, approach.fine ? Z_FINE_STEP : Z_COARSE_STEP);
            approach.stage = APPROACH_SET_Z;
        }
        break;
    }
    case APPROACH_CONFIRM: {
        if (!sample_adc_filtered(&filtered)) { control_fault(); break; }
        double value = measured_delta();
        approach.confirm_sum += value;
        ++approach.confirm_count;
        approach.at = micros_u32() + ANALOG_SETTLE_US;
        bool same = (value >= 0) == approach.positive;
        if ((ctrl.flags & CTRL_FLAG_POLARITY_CHECK) && !same && fabs(value) >= guard.target) {
            unsigned flip_run = approach.lock_samples / 4u;
            if (flip_run < TARGET_CONFIRM) flip_run = TARGET_CONFIRM;
            if (++approach.opposite_run >= flip_run) {
                approach_abort(RESULT_UNSTABLE);
                break;
            }
        } else {
            approach.opposite_run = 0;
        }
        if (approach.confirm_count < approach.lock_samples) break;
        unsigned n = approach.confirm_count;
        double average = approach.confirm_sum / n;
        bool stable = (!(ctrl.flags & CTRL_FLAG_POLARITY_CHECK) || (average >= 0) == approach.positive) &&
                      fabs(average) >= guard.target;
        if (stable) {
            approach_lock();
            break;
        }
        /* A transient hit that does not survive stationary averaging is
           treated as noise and the search continues from the next Z code. */
        approach.confirm_count = 0;
        approach.confirm_sum = 0;
        approach.opposite_run = 0;
        approach.fine_count = 0;
        if (z_at_extend(approach.z)) {
            approach.stage = APPROACH_RETRACT;
        } else {
            approach.z = z_step_toward_extend(approach.z, approach.fine ? Z_FINE_STEP : Z_COARSE_STEP);
            approach.stage = APPROACH_SET_Z;
        }
        approach.at = now;
        break;
    }
    }
}

static uint16_t raster_code(uint16_t start, uint16_t end, uint16_t point, uint16_t count)
{
    if (count == 1) {
        return start;
    }
    return (uint16_t)(start + ((int64_t)end - start) * point / (count - 1));
}

static bool send_scan(uint16_t row, uint16_t offset, uint8_t count, uint8_t channel, const uint16_t *values)
{
    uint8_t data[6 + 2 * SCAN_CHUNK_SIZE];
    write_le16(data, row);
    write_le16(data + 2, offset);
    data[4] = count;
    data[5] = channel;
    for (uint8_t i = 0; i < count; ++i) {
        write_le16(data + 6 + 2 * i, values[i]);
    }
    return send_event(EVT_SCAN_LINE, data, 6 + 2 * count);
}

/* Move the start and flyback one code per tick, leaving the loop free for STOP and feedback. */
static bool scan_slew(uint8_t channel, uint16_t target)
{
    uint16_t code = ad5761_code(channel);
    if (code == target) return true;
    ad5761_write(channel, code < target ? code + 1 : code - 1);
    return false;
}

static void scan_poll(uint32_t now)
{
    switch (scan.stage) {
    case SCAN_POSITION:
    case SCAN_RETRACE:
        pid_poll(now);
        if (operation == OP_SCAN && time_reached(now, scan.at)) {
            bool x_ready = scan.stage == SCAN_RETRACE || scan_slew(DAC_X, scan.x0);
            bool y_ready = scan_slew(DAC_Y, scan.y0);
            scan.at = micros_u32() + SETTLE_US;
            if (x_ready && y_ready) scan.stage = scan.row == scan.nx ? SCAN_END : SCAN_SET;
        }
        break;
    case SCAN_SET:
        /* Match SCST: one row at each X, with Y varying across that row. */
        if (scan.col == 0) {
            ad5761_write(DAC_X, raster_code(scan.x0, scan.x1, scan.row, scan.nx));
        }
        ad5761_write(DAC_Y, raster_code(scan.y0, scan.y1, scan.col, scan.ny));
        scan.adc_sum = scan.z_sum = scan.taken = 0;
        scan.at = micros_u32() + SETTLE_US;
        scan.stage = SCAN_SAMPLE;
        break;
    case SCAN_SAMPLE:
        if (!time_reached(now, scan.at) || (pid.enabled && !time_reached(now, sample_at))) {
            break;
        }
        if (!acquire_group(pid.enabled, true)) {
            control_fault();
            break;
        }
        /* Pair the conversion with the Z that was applied during sampling. */
        scan.adc_sum += measured_q16;
        scan.z_sum += ad5761_code(DAC_Z);
        if (pid.enabled) {
            pid_update(now);
            if (operation != OP_SCAN) return;
            sample_at = now + SAMPLE_PERIOD_US;
        }
        if (++scan.taken == scan.samples) {
            scan.raw[scan.count] = point_mean(scan.adc_sum, scan.samples);
            scan.z[scan.count] = (uint16_t)(scan.z_sum / scan.samples);
            ++scan.count;
            ++scan.col;
            scan.stage = (scan.count == SCAN_CHUNK_SIZE || scan.col == scan.ny) ? SCAN_SEND_Z : SCAN_SET;
        }
        scan.at = now + SAMPLE_PERIOD_US;
        break;
    case SCAN_SEND_Z:
        pid_poll(now);
        if (operation == OP_SCAN && send_scan(scan.row, scan.offset, scan.count, 0, scan.z)) {
            scan.stage = SCAN_SEND_ADC;
        }
        break;
    case SCAN_SEND_ADC:
        pid_poll(now);
        if (operation == OP_SCAN && send_scan(scan.row, scan.offset, scan.count, 1, scan.raw)) {
            scan.count = 0;
            scan.offset = scan.col;
            scan.stage = SCAN_SET;
            if (scan.col == scan.ny) {
                scan.offset = scan.col = 0;
                ++scan.row;
                scan.at = micros_u32() + SETTLE_US;
                scan.stage = SCAN_RETRACE;
            }
        }
        break;
    case SCAN_END:
        pid_poll(now);
        if (operation == OP_SCAN && send_scan(UINT16_MAX, 0, 0, 0, NULL)) {
            operation = OP_NONE;
        }
        break;
    }
}

static void iv_poll(uint32_t now)
{
    switch (iv.stage) {
    case IV_SET:
        ad5761_write(DAC_BIAS, iv.bias);
        iv.taken = iv.sum = 0;
        iv.at = micros_u32() + ANALOG_SETTLE_US;
        iv.stage = IV_SAMPLE;
        break;
    case IV_SAMPLE: {
        if (!time_reached(now, iv.at)) {
            break;
        }
        if (!acquire_group(pid.enabled, true)) {
            control_fault();
            break;
        }
        iv.sum += measured_q16;
        iv.at = now + SAMPLE_PERIOD_US;
        if (++iv.taken != iv.samples) {
            break;
        }
        uint8_t *point = iv.packet + 3 + 4 * iv.count;
        write_le16(point, iv.bias);
        write_le16(point + 2, point_mean(iv.sum, iv.samples));
        ++iv.count;
        iv.finished = iv.bias == iv.end;
        if (!iv.finished) {
            int32_t next;
            if (iv.bias < iv.end) {
                next = (int32_t)iv.bias + iv.increment;
                iv.bias = (uint16_t)(next >= iv.end ? iv.end : next);
            } else {
                next = (int32_t)iv.bias - iv.increment;
                iv.bias = (uint16_t)(next <= iv.end ? iv.end : next);
            }
        } else {
            ad5761_write(DAC_BIAS, iv.original_bias);
        }
        iv.stage = (iv.finished || iv.count == IV_CHUNK_SIZE) ? IV_SEND : IV_SET;
        break;
    }
    case IV_SEND:
        write_le16(iv.packet, (uint16_t)iv.offset);
        iv.packet[2] = iv.count;
        if (send_event(EVT_IV_CHUNK, iv.packet, 3 + 4 * iv.count)) {
            iv.offset += iv.count;
            iv.count = 0;
            iv.stage = iv.finished ? IV_END : IV_SET;
        }
        break;
    case IV_END:
        write_le16(iv.packet, (uint16_t)iv.offset);
        iv.packet[2] = 0;
        if (send_event(EVT_IV_CHUNK, iv.packet, 3)) {
            if (pid.enabled) {
                pid.base = ad5761_code(DAC_Z);
                pid.integral = 0;
                pid.primed = false;
                pid.hold_first_update = true;
                sample_at = micros_u32() + ANALOG_SETTLE_US;
            }
            operation = OP_NONE;
        }
        break;
    }
}

static void maintenance_poll(void)
{
    switch (maintenance.stage) {
    case MAINT_NONE:
        break;
    case MAINT_RESET:
        if (ad5761_reset_poll()) {
            adc_ok = drv_adc_init();
            sample_adc();
            operation_fault = false;
            guard.report = false;
            maintenance.stage = maintenance.ack_reset ? MAINT_RESET_ACK : MAINT_NONE;
        }
        break;
    case MAINT_RESET_ACK:
        if (proto_tx_free() > 1) {
            send_ack(CMD_RESET, maintenance.seq, adc_ok ? ERR_OK : ERR_HW_FAULT);
            maintenance.stage = MAINT_NONE;
        }
        break;
    case MAINT_TEST_ADC:
        if (maintenance.mask & TEST_ADC) {
            ads8685_test_t test = drv_adc_self_test();
            adc_ok = test.spi_ok && test.avdd_ok;
            if (adc_ok) { operation_fault = false; guard.report = false; }
            sample_adc();
            maintenance.report[0] = (test.spi_ok ? 1 : 0) | (test.avdd_ok ? 2 : 0);
            maintenance.report[1] = test.rvs_low;
            maintenance.report[2] = test.rvs_high;
            write_le16(maintenance.report + 3, test.id_readback);
            write_le16(maintenance.report + 5, test.alarm);
            write_le16(maintenance.report + 7, test.raw);
        }
        if (maintenance.mask & TEST_DAC) {
            ad5761_reset_begin();
            maintenance.stage = MAINT_TEST_DAC;
        } else {
            maintenance.stage = MAINT_TEST_MOTOR;
        }
        break;
    case MAINT_TEST_DAC:
        if (ad5761_reset_poll()) {
            /* The board routes no DAC readback signal to the MCU. */
            maintenance.report[0] |= 4;
            maintenance.report[9] = 1;
            maintenance.stage = MAINT_TEST_MOTOR;
        }
        break;
    case MAINT_TEST_MOTOR:
        if (!(maintenance.mask & TEST_MOTOR) || maintenance.cancelled) {
            maintenance.stage = MAINT_TEST_OUT;
        } else if (!stepper_running()) {
            if (maintenance.motor_leg == 0) {
                maintenance.motor_origin = stepper_position();
                int32_t steps = maintenance.motor_origin > INT32_MAX - 4 ? -4 : 4;
                maintenance.motor_leg = stepper_move(steps, APPROACH_STEP_US) ? 1 : 3;
            } else if (maintenance.motor_leg == 1) {
                int32_t steps = maintenance.motor_origin - stepper_position();
                maintenance.motor_leg = stepper_move(steps, APPROACH_STEP_US) ? 2 : 3;
            } else {
                if (maintenance.motor_leg == 2 && stepper_position() == maintenance.motor_origin) {
                    maintenance.report[0] |= 8;
                    maintenance.report[10] = 1;
                }
                maintenance.stage = MAINT_TEST_OUT;
            }
        }
        break;
    case MAINT_TEST_OUT:
        if (!maintenance.publish_test ||
            send_event(EVT_SELF_TEST, maintenance.report, sizeof(maintenance.report))) {
            maintenance.stage = MAINT_NONE;
        }
        break;
    }
}

static bool motion_busy(void)
{
    return operation != OP_NONE || maintenance.stage != MAINT_NONE;
}

static bool exclusive_busy(void)
{
    return motion_busy() || stepper_running() || wave.mode != WAVE_OFF;
}

static proto_error_t config_wave(const uint8_t *p)
{
    uint16_t frequency = read_le16(p + 2);
    int16_t amplitude = (int16_t)read_le16(p + 4);
    int16_t offset = (int16_t)read_le16(p + 6);
    if (p[0] >= DAC_CHANNELS || p[1] > WAVE_SINE ||
        (p[1] != WAVE_OFF && (frequency == 0 || amplitude < 0 || amplitude > 10000 ||
                             offset - amplitude < -10000 || offset + amplitude > 10000))) {
        return ERR_BAD_ARG;
    }
    if (p[1] == WAVE_OFF) {
        wave.mode = WAVE_OFF;
        stream.pending = false;
        return ERR_OK;
    }
    if (motion_busy() || pid.enabled || stepper_running()) {
        return ERR_BUSY;
    }
    if (!channel_inside_rails(p[0], ad5761_from_mv(offset - amplitude)) ||
        !channel_inside_rails(p[0], ad5761_from_mv(offset + amplitude))) return ERR_BAD_ARG;
    wave.channel = p[0];
    wave.mode = p[1];
    wave.frequency = frequency;
    wave.amplitude = amplitude;
    wave.offset = offset;
    wave.phase = 0;
    wave.at = micros_u32();
    stream.pending = false;
    return ERR_OK;
}

static bool decode_gains(const uint8_t *p, float gains[3])
{
    for (unsigned i = 0; i < 3; ++i) {
        uint32_t bits = read_le32(p + 4 * i);
        memcpy(&gains[i], &bits, sizeof(bits));
        if (!isfinite(gains[i]) || gains[i] < 0) return false;
    }
    return gains[0] > 0 || gains[1] > 0 || gains[2] > 0;
}

static void arm_guard(uint16_t limit, uint16_t target)
{
    memset(&guard, 0, sizeof guard);
    guard.limit = limit;
    guard.target = center_distance(target);
    guard.report = true;
    memset(&approach, 0, sizeof approach);
    approach.origin = stepper_position();
}

static proto_error_t config_pid(const uint8_t *p, bool extended)
{
    if (p[14] > 1) return ERR_BAD_ARG;
    if (exclusive_busy()) return ERR_BUSY;
    if (p[14] == 0) {
        if (pid.enabled) guard.reason = RESULT_STOP;
        pid.enabled = false;
        return ERR_OK;
    }
    if (pid.enabled) return ERR_BUSY;
    float gains[3];
    uint16_t target = read_le16(p + 12);
    uint16_t z = ad5761_code(DAC_Z);
    if (target == 0 || target == 0x8000 || target == UINT16_MAX ||
        !decode_gains(p, gains) || ad5761_code(DAC_BIAS) == DAC_ZERO_CODE ||
        z < ctrl.z_min || z > ctrl.z_max || !feedback_inside_rails()) return ERR_BAD_ARG;
    if (!adc_ok || operation_fault) return ERR_HW_FAULT;
    uint16_t limit = limit_codes(extended ? read_le16(p + 15) : MAX_LIMIT_PA);
    if (limit <= center_distance(target) || center_distance(target) < 3 * noise_counts()) return ERR_BAD_ARG;
    arm_guard(limit, target);
    if (!acquire_group(true, true)) {
        operation_fault = true;
        return ERR_HW_FAULT;
    }
    pid.kp = gains[0];
    pid.ki = gains[1];
    pid.kd = gains[2];
    pid.target_log = log_current(guard.target);
    pid.enabled = true;
    pid.base = ad5761_code(DAC_Z);
    pid.integral = 0;
    pid.primed = false;
    pid.proportional_offset = 0;
    pid.hold_first_update = true;
    operation_fault = false;
    sample_at = micros_u32();
    return ERR_OK;
}

static proto_error_t start_approach(const uint8_t *p, uint8_t length)
{
    float gains[3];
    bool with_gains = length >= 20;
    int8_t direction = length == 25 ? (int8_t)p[20] : 1;
    uint16_t hold = length == 25 ? read_le16(p + 21) : DEFAULT_HOLD_MS;
    uint16_t pa = length == 25 ? read_le16(p + 23) : MAX_LIMIT_PA;
    uint16_t interval = read_le16(p + 2);
    uint32_t max_steps = read_le32(p + 4);
    int64_t end = stepper_position() + (int64_t)direction * max_steps;
    uint16_t target = read_le16(p);
    if (target == 0 || target == 0x8000 || target == UINT16_MAX ||
        !feedback_inside_rails() || ad5761_code(DAC_BIAS) == DAC_ZERO_CODE ||
        (with_gains && !decode_gains(p + 8, gains)) ||
        (direction != 1 && direction != -1) || hold < 5 || hold > 50 ||
        interval == 0 || max_steps == 0 || end > INT32_MAX || end < INT32_MIN) {
        return ERR_BAD_ARG;
    }
    if (exclusive_busy() || pid.enabled) return ERR_BUSY;
    if (!adc_ok || operation_fault) return ERR_HW_FAULT;
    uint16_t limit = limit_codes(pa);
    if (limit <= center_distance(target) || center_distance(target) < 3 * noise_counts()) return ERR_BAD_ARG;
    arm_guard(limit, target);
    uint16_t initial;
    bool initial_hit = false;
    for (unsigned i = 0; i < TARGET_CONFIRM; ++i) {
        if (!sample_adc_filtered(&initial)) {
            if (!guard.reason) guard.reason = RESULT_ADC;
            operation_fault = true;
            return ERR_HW_FAULT;
        }
        if (approach_target_run(initial)) {
            initial_hit = true;
            break;
        }
    }
    if (initial_hit) {
        if (!guard.reason) guard.reason = RESULT_PRESTEP;
        operation_fault = true;
        return ERR_HW_FAULT;
    }
    if (with_gains) {
        pid.kp = gains[0];
        pid.ki = gains[1];
        pid.kd = gains[2];
    }
    approach.interval = interval;
    approach.remaining = approach.total = max_steps;
    approach.direction = direction;
    approach.hold_ms = hold;
    begin_baseline();
    operation_fault = false;
    operation = OP_APPROACH;
    return ERR_OK;
}

static proto_error_t start_scan(const uint8_t *p)
{
    uint16_t nx = read_le16(p + 4), ny = read_le16(p + 10), samples = read_le16(p + 12);
    if (!nx || !ny || !samples) {
        return ERR_BAD_ARG;
    }
    if (exclusive_busy()) {
        return ERR_BUSY;
    }
    if (!adc_ok || operation_fault) {
        return ERR_HW_FAULT;
    }
    /* Each axis moves monotonically between endpoints. Check the outer
       envelope including the current position and the full feedback range. */
    uint16_t x[3] = {ad5761_code(DAC_X), read_le16(p), read_le16(p + 2)};
    uint16_t y[3] = {ad5761_code(DAC_Y), read_le16(p + 6), read_le16(p + 8)};
    for (unsigned i = 0; i < 3; ++i) {
        if (!inside_rails(x[i], y[i], ad5761_code(DAC_Z)) ||
            (pid.enabled && (!inside_rails(x[i], y[i], ctrl.z_min) || !inside_rails(x[i], y[i], ctrl.z_max)))) {
            return ERR_BAD_ARG;
        }
    }
    scan.x0 = read_le16(p);
    scan.x1 = read_le16(p + 2);
    scan.y0 = read_le16(p + 6);
    scan.y1 = read_le16(p + 8);
    scan.nx = nx;
    scan.ny = ny;
    scan.samples = samples;
    scan.row = scan.col = scan.offset = scan.count = 0;
    scan.stage = SCAN_POSITION;
    scan.at = micros_u32();
    operation_fault = false;
    operation = OP_SCAN;
    return ERR_OK;
}

static proto_error_t start_iv(const uint8_t *p)
{
    uint16_t step = read_le16(p + 4), samples = read_le16(p + 6);
    /* The end marker carries a uint16 point count. */
    uint16_t start = read_le16(p), end = read_le16(p + 2);
    uint32_t span = start > end ? start - end : end - start;
    if (!step || !samples || (span + step - 1u) / step >= UINT16_MAX) {
        return ERR_BAD_ARG;
    }
    if (exclusive_busy()) {
        return ERR_BUSY;
    }
    if (!adc_ok || operation_fault) {
        return ERR_HW_FAULT;
    }
    iv.bias = read_le16(p);
    iv.end = read_le16(p + 2);
    iv.increment = step;
    iv.samples = samples;
    iv.original_bias = ad5761_code(DAC_BIAS);
    iv.offset = iv.count = 0;
    iv.stage = IV_SET;
    operation_fault = false;
    operation = OP_IV;
    return ERR_OK;
}

static bool motor_delay_valid(uint32_t delay)
{
    return delay >= STEPPER_MIN_DELAY_US && delay <= STEPPER_MAX_DELAY_US;
}

static proto_error_t dispatch(uint8_t type, const uint8_t *p, uint8_t length)
{
    switch (type) {
    case CMD_SELF_TEST:
        if (p[0] != 0xFF && (p[0] & ~TEST_ALL)) return ERR_BAD_ARG;
        if (exclusive_busy() || pid.enabled) return ERR_BUSY;
        stream.pending = false;
        memset(maintenance.report, 0, sizeof(maintenance.report));
        maintenance.mask = p[0] & TEST_ALL;
        maintenance.motor_leg = 0;
        maintenance.cancelled = false;
        maintenance.publish_test = true;
        maintenance.stage = MAINT_TEST_ADC;
        return ERR_OK;
    case CMD_SET_STREAM: {
        uint16_t rate = read_le16(p + 1);
        if (p[0] > 2 || rate == 0 || rate > 100) return ERR_BAD_ARG;
        stream.enabled = p[0] != 0;
        stream.extended = p[0] == 2;
        stream.rate = rate;
        stream.pending = false;
        stream.at = micros_u32();
        return ERR_OK;
    }
    case CMD_SET_BOARD: {
        if (!drv_adc_set_board((board_mode_t)p[0])) return ERR_BAD_ARG;
        stop_motion();
        if (maintenance.stage == MAINT_TEST_ADC ||
            maintenance.stage == MAINT_TEST_MOTOR ||
            maintenance.stage == MAINT_TEST_OUT) {
            maintenance.stage = MAINT_NONE;
        }
        /* Let a DAC reset already in progress finish without publishing the old ADC report. */
        maintenance.publish_test = false;
        adc_ok = drv_adc_init();
        operation_fault = false;
        guard.report = false;
        sample_adc();
        stream.pending = false;
        stream.at = micros_u32();
        return ERR_OK;
    }
    case CMD_SET_ADC_RANGE:
#ifdef PANDA_H1
        return ERR_BAD_ARG; /* LTC2326-16 is fixed at ±10.24 V. */
#else
        if (drv_adc_get_board() != BOARD_MODE_SELF || p[0] > ADS8685_RANGE_MAX) return ERR_BAD_ARG;
        if (exclusive_busy() || pid.enabled) return ERR_BUSY;
        adc_ok = ads8685_set_range(p[0]);
        sample_adc();
        stream.pending = false;
        stream.at = micros_u32();
        if (!adc_ok || (adc.flags & (ADC_RVS_OK | ADC_RANGE_ERROR | ADC_AVDD_LOW | ADC_AVDD_HIGH)) != ADC_RVS_OK)
            return ERR_HW_FAULT;
        return ERR_OK;
#endif
    case CMD_SET_CTRL_CFG: {
        int8_t z_pol = (int8_t)p[0];
        uint16_t z_min = read_le16(p + 1);
        uint16_t z_max = read_le16(p + 3);
        uint8_t flags = p[5];
        if ((z_pol != 1 && z_pol != -1) || z_min >= z_max || (flags & ~CTRL_FLAGS_ALL)) {
            return ERR_BAD_ARG;
        }
        if (exclusive_busy() || pid.enabled) {
            return ERR_BUSY;
        }
        ctrl.z_polarity = z_pol;
        ctrl.z_min = z_min;
        ctrl.z_max = z_max;
        ctrl.flags = flags;
        return ERR_OK;
    }
    case CMD_DAC_SET_ONE:
        if (p[0] >= DAC_CHANNELS) return ERR_BAD_ARG;
        if (motion_busy() || pid.enabled) return ERR_BUSY;
        if (wave.mode != WAVE_OFF && wave.channel != p[0]) return ERR_BUSY;
        if (!channel_inside_rails(p[0], read_le16(p + 1))) return ERR_BAD_ARG;
        wave.mode = WAVE_OFF;
        ad5761_write(p[0], read_le16(p + 1));
        /* A snapshot held back by the USB TX reserve predates this write.
           Discard it so the first telemetry after the ACK uses the new codes. */
        stream.pending = false;
        return ERR_OK;
    case CMD_DAC_SET_ALL: {
        if (motion_busy() || pid.enabled) return ERR_BUSY;
        uint16_t codes[DAC_CHANNELS];
        for (uint8_t ch = 0; ch < DAC_CHANNELS; ++ch) {
            codes[ch] = read_le16(p + 2 * ch);
        }
        if (!inside_rails(codes[DAC_X], codes[DAC_Y], codes[DAC_Z])) return ERR_BAD_ARG;
        wave.mode = WAVE_OFF;
        ad5761_write_all(codes);
        stream.pending = false;
        return ERR_OK;
    }
    case CMD_DAC_WAVE_CFG:
        return config_wave(p);
    case CMD_MOTOR_MOVE:
        if (!motor_delay_valid(read_le16(p + 4))) return ERR_BAD_ARG;
        if (exclusive_busy() || pid.enabled) return ERR_BUSY;
        return stepper_move((int32_t)read_le32(p), read_le16(p + 4)) ? ERR_OK : ERR_BAD_ARG;
    case CMD_MOTOR_JOG: {
        int8_t dir = (int8_t)p[0];
        uint16_t delay = read_le16(p + 1);
        if (dir == 0) {
            stepper_stop();
            if (operation == OP_APPROACH) {
                guard.reason = RESULT_STOP;
                operation = OP_NONE;
            }
            if (maintenance.stage >= MAINT_TEST_ADC && maintenance.stage <= MAINT_TEST_MOTOR) {
                maintenance.cancelled = true;
            }
            return ERR_OK;
        }
        if (dir < -1 || dir > 1 || !motor_delay_valid(delay)) return ERR_BAD_ARG;
        if (motion_busy() || pid.enabled || wave.mode != WAVE_OFF ||
            (stepper_running() && !stepper_jogging())) return ERR_BUSY;
        stepper_jog(dir, delay);
        return ERR_OK;
    }
    case CMD_MOTOR_ZERO:
        if (motion_busy() || stepper_running()) return ERR_BUSY;
        stepper_zero();
        return ERR_OK;
    case CMD_APPROACH_START:
        return start_approach(p, length);
    case CMD_PID_CFG:
        return config_pid(p, length == 17);
    case CMD_SCAN_START:
        return start_scan(p);
    case CMD_IV_START:
        return start_iv(p);
    default:
        return ERR_UNKNOWN_CMD;
    }
}

static int command_length(uint8_t type)
{
    switch (type) {
    case CMD_PA4_SAW: return 8;
    case CMD_CROSSTALK: return 5;
    case CMD_PING: case CMD_STOP: case CMD_RESET: case CMD_MOTOR_ZERO: return 0;
    case CMD_SELF_TEST: case CMD_SET_BOARD: case CMD_SET_ADC_RANGE: return 1;
    case CMD_SET_STREAM: case CMD_DAC_SET_ONE: case CMD_MOTOR_JOG: return 3;
    case CMD_MOTOR_MOVE: case CMD_SET_CTRL_CFG: return 6;
    case CMD_DAC_SET_ALL: case CMD_DAC_WAVE_CFG: case CMD_APPROACH_START: case CMD_IV_START: return 8;
    case CMD_SCAN_START: return 14;
    case CMD_PID_CFG: return 15;
    default: return -1;
    }
}

static bool command_poll(void)
{
    /* Act on a verified STOP even when earlier replies are waiting for USB IN. */
    bool stop_pending = proto_stop_pending();
    if (stop_pending) {
        stop_motion();
    }
    proto_frame_t frame;
    if (!proto_peek(&frame)) {
        return false;
    }
    bool stop = frame.crc_ok && frame.type == CMD_STOP && frame.length == 0;
    if (stop) {
        stop_motion();
    }
    if (proto_tx_free() <= (stop ? 0u : 1u)) {
        return false;
    }
    proto_consume();
    /* Never average through a configuration, motion or test boundary. */
    if (frame.crc_ok && frame.type != CMD_PING) {
        monitor.count = monitor.index = 0;
        monitor.invalid = false;
    }

    int length = command_length(frame.type);
    if (!frame.crc_ok) {
        send_ack(frame.type, frame.seq, ERR_CRC);
    } else if (length < 0) {
        send_ack(frame.type, frame.seq, ERR_UNKNOWN_CMD);
    } else if (frame.length != length && !(frame.type == CMD_APPROACH_START &&
               (frame.length == 20 || frame.length == 25)) &&
               !(frame.type == CMD_PID_CFG && frame.length == 17)) {
        send_ack(frame.type, frame.seq, ERR_BAD_LEN);
    } else if (frame.type == CMD_PING) {
        uint8_t pong[7] = {1, 9, CONTROLLER_PINOUT};
        write_le32(pong + 3, HAL_GetTick());
        proto_send(EVT_PONG, frame.seq, pong, sizeof(pong));
    } else if (stop) {
        send_ack(frame.type, frame.seq, ERR_OK);
    } else if (stop_pending && frame.type != CMD_SET_STREAM) {
        send_ack(frame.type, frame.seq, ERR_BUSY);
    } else if (xtalk_pending() && frame.type != CMD_RESET) {
        send_ack(frame.type, frame.seq, ERR_BUSY);
    } else if (frame.type == CMD_PA4_SAW) {
        uint16_t peak = read_le16(frame.payload + 4);
        uint16_t cycles = read_le16(frame.payload + 6);
        proto_error_t result = ERR_OK;
        if (memcmp(frame.payload, "PA4S", 4) || peak > 4095 || cycles > 300 ||
            ((peak == 0) != (cycles == 0))) {
            result = ERR_BAD_ARG;
        } else if (peak == 0) {
            pa4_saw_stop();
        } else if (exclusive_busy() || pid.enabled || pa4_saw_active() || proto_capture_cancelled()) {
            result = ERR_BUSY;
        } else if (!adc_ok || operation_fault || !sample_adc()) {
            result = ERR_HW_FAULT;
        } else {
            for (unsigned i = 0; i < DAC_CHANNELS; ++i)
                if (ad5761_code(i) != DAC_ZERO_CODE) result = ERR_BUSY;
            if (result == ERR_OK && !pa4_saw_start(peak, cycles)) result = ERR_HW_FAULT;
        }
        stream.pending = false;
        send_ack(frame.type, frame.seq, result);
    } else if (pa4_saw_active() && frame.type != CMD_RESET && frame.type != CMD_SET_STREAM) {
        send_ack(frame.type, frame.seq, ERR_BUSY);
    } else if (frame.type == CMD_CROSSTALK) {
        proto_error_t result;
        if (memcmp(frame.payload, XTALK_REQUEST, 4) || frame.payload[4] >= DAC_CHANNELS)
            result = ERR_BAD_ARG;
        else if (exclusive_busy() || pid.enabled || stream.enabled || stream.pending)
            result = ERR_BUSY;
        else if (!adc_ok || operation_fault || !sample_adc() || adc.flags != XTALK_ADC_FLAGS)
            result = ERR_HW_FAULT;
        else {
            result = xtalk_run(frame.payload[4], frame.seq);
            if (result == ERR_HW_FAULT) operation_fault = true;
        }
        send_ack(frame.type, frame.seq, result);
        /* Process link changes before reading any commands received during capture. */
        return false;
    } else if (frame.type == CMD_RESET) {
        if (maintenance.stage == MAINT_RESET || maintenance.stage == MAINT_RESET_ACK) {
            send_ack(frame.type, frame.seq, ERR_BUSY);
        } else {
            stop_motion();
            if (maintenance.stage >= MAINT_TEST_ADC && maintenance.stage <= MAINT_TEST_OUT &&
                maintenance.publish_test) {
                /* Complete the accepted test with the results collected before RESET. */
                proto_send(EVT_SELF_TEST, event_seq++, maintenance.report, sizeof(maintenance.report));
            }
            stepper_zero();
            stream.pending = false;
            ad5761_reset_begin();
            maintenance.seq = frame.seq;
            maintenance.ack_reset = true;
            maintenance.stage = MAINT_RESET;
        }
    } else {
        send_ack(frame.type, frame.seq, dispatch(frame.type, frame.payload, frame.length));
    }
    return true;
}

static void report_approach(void)
{
    if (!guard.report) return;
    uint8_t stage = pid.enabled ? TRACE_PID : TRACE_END;
    if (operation == OP_APPROACH) {
        switch (approach.stage) {
        case APPROACH_BASELINE: case APPROACH_QUIET: stage = TRACE_BASE; break;
        case APPROACH_RETRACT: stage = TRACE_RETRACT; break;
        case APPROACH_MOVE: case APPROACH_WAIT: stage = TRACE_MOVE; break;
        case APPROACH_SETTLE: stage = TRACE_WAIT; break;
        case APPROACH_CONFIRM: stage = TRACE_VERIFY; break;
        default:
            stage = approach.fine ? TRACE_FINE : TRACE_COARSE;
        }
    }
    uint8_t p[26] = {stage, guard.reason};
    int64_t delta = (int64_t)stepper_position() - approach.origin;
    write_le32(p + 2, (uint32_t)(delta < 0 ? -delta : delta));
    write_le32(p + 6, approach.total);
    write_le16(p + 10, approach.baseline);
    write_le16(p + 12, approach.mean);
    write_le16(p + 14, approach.span);
    write_le16(p + 16, approach.sigma);
    write_le16(p + 18, approach.peak);
    write_le16(p + 20, guard.target);
    p[22] = approach.baseline_count;
    p[23] = approach.excursions;
    write_le16(p + 24, approach.core_span);
    if (send_event(EVT_APPROACH_STATUS, p, sizeof p) && stage == TRACE_END)
        guard.report = false;
}

/* Only for a stationary, idle instrument. Sample once per nominal ms without
   blocking the command loop for the whole window. Hold failures until sent. */
static void monitor_poll(uint32_t now)
{
    if (monitor.invalid) return;
    if (monitor.count && !time_reached(now, monitor.at)) return;
    if (!monitor.count || now - monitor.at >= SAMPLE_PERIOD_US) {
        monitor.count = monitor.index = 0;
        monitor.at = now;
    }
    monitor.at += SAMPLE_PERIOD_US;
    if (!sample_adc()) {
        monitor.invalid = true;
        monitor.count = monitor.index = 0;
        return;
    }
    monitor.codes[monitor.index] = adc.raw;
    monitor.index = (monitor.index + 1u) % IDLE_WINDOW;
    if (monitor.count < IDLE_WINDOW) ++monitor.count;
    if (monitor.count < 4) return;
    uint16_t lo = UINT16_MAX, hi = 0;
    uint32_t sum = 0;
    for (unsigned i = 0; i < monitor.count; ++i) {
        uint16_t v = monitor.codes[i];
        if (v < lo) lo = v;
        if (v > hi) hi = v;
        sum += v;
    }
    measured_q16 = (uint32_t)(((uint64_t)(sum - lo - hi) << 16) / (monitor.count - 2u));
}

static void telemetry_poll(uint32_t now)
{
    if (!stream.enabled || !proto_usb_connected() || maintenance.stage != MAINT_NONE) {
        return;
    }
    bool stationary = stream.extended && system_state() == STATE_IDLE && !pa4_saw_active();
    if (stationary) {
        monitor_poll(now);
    } else {
        monitor.count = monitor.index = 0;
        monitor.invalid = false;
    }
    if (!stream.pending && time_reached(now, stream.at)) {
        if (!stationary && operation == OP_NONE && !pid.enabled && maintenance.stage == MAINT_NONE) {
            if (!sample_adc() && pa4_saw_active()) {
                pa4_saw_stop();
                operation_fault = true;
            }
        }
        uint8_t *p = stream.packet;
        write_le32(p, HAL_GetTick());
        for (uint8_t ch = 0; ch < DAC_CHANNELS; ++ch) {
            write_le16(p + 4 + 2 * ch, ad5761_code(ch));
        }
        write_le16(p + 12, stream.extended ? last_conversion : adc.raw);
        if (stream.extended) write_le32(p + 22, measured_q16);
        monitor.invalid = false;
        p[14] = adc.flags | (adc_ok ? 0 : ADC_TEST_FAILED) | (dac_power_alert() ? ADC_DAC_ALERT_BIT : 0);
        write_le32(p + 15, (uint32_t)stepper_position());
        bool pa4 = pa4_saw_active();
        p[19] = pa4 ? STATE_WAVE : system_state();
        p[20] = pa4 ? 4 : wave.channel;
        p[21] = pa4 ? WAVE_SAW : wave.mode;
        stream.pending = true;
    }
    if (stream.pending && send_event(EVT_TELEMETRY, stream.packet, stream.extended ? 26 : 22)) {
        stream.pending = false;
        report_approach();
        uint32_t period = 1000000u / stream.rate;
        stream.at += period;
        if (time_reached(now, stream.at)) {
            stream.at = now + period;
        }
    }
}

void stm_engine_init(void)
{
    stepper_init();
    ad5761_init();
    adc_ok = drv_adc_init();
}

void stm_engine_poll(void)
{
    if (proto_usb_poll()) {
        stop_motion();
        event_seq = 0;
        stream.enabled = false;
        stream.at = micros_u32();
        stream.pending = false;
        maintenance.ack_reset = false;
        maintenance.publish_test = false;
        if (maintenance.stage == MAINT_RESET_ACK || maintenance.stage == MAINT_TEST_OUT) {
            maintenance.stage = MAINT_NONE;
        }
    }
    if (proto_usb_connected()) {
        for (unsigned i = 0; i < 8 && command_poll(); ++i) {}
        xtalk_tx_poll();
    }

    uint32_t now = micros_u32();
    if (dac_power_alert()) {
        if (!operation_fault || operation != OP_NONE || pid.enabled || stepper_running() || wave.mode != WAVE_OFF) {
            approach_abort(RESULT_POWER);
        }
    }
    stepper_poll(now);
    maintenance_poll();
    wave_poll(now);

    switch (operation) {
    case OP_APPROACH: approach_poll(now); break;
    case OP_SCAN: scan_poll(now); break;
    case OP_IV: iv_poll(now); break;
    case OP_NONE: pid_poll(now); break;
    }

    telemetry_poll(now);
    uint32_t ms = HAL_GetTick();
    if (time_reached(ms, led_at)) {
        HAL_GPIO_TogglePin(LED1_GPIO_Port, LED1_Pin);
        led_at = ms + 500u;
    }
}
