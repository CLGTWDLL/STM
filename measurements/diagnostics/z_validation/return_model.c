/* Simulation-only finite pulse experiment. No USB entry point. This translation
 * unit is built with the project's fake HAL, never for the target processor. */
#if !defined(XTALK_TEST) || !defined(PA4_TEST) || defined(__arm__) || defined(__thumb__)
#error PC-only model
#endif
#include "stm_engine.c"

static struct {
    bool live, used;
    uint16_t origin;
    uint32_t start, next, elapsed;
    const char *result;
} trial;

static bool eligible(void) {
    return !trial.used && !trial.live && !proto_capture_cancelled() &&
        system_state()==STATE_IDLE && !operation_fault && adc_ok &&
        !exclusive_busy() && !stepper_running() && !pid.enabled &&
        wave.mode==WAVE_OFF && !pa4_saw_active() && !dac_power_alert() &&
        maintenance.stage==MAINT_NONE;
}

static bool input_ok(void) {
    // Use the project ADC driver and its H2 calibration. Check before averaging.
    if (!sample_adc() || adc_group()!=3) return false;
    uint16_t cut=limit_codes(2000);
    return cut && center_distance(adc.raw)<cut && fabs(adc_delta(adc.raw))<cut;
}

bool fixture_pulse(bool isolated_mock) {
    if (!isolated_mock || !eligible()) return false;
    uint16_t z=ad5761_code(DAC_Z);
    if (z!=40000 || ad5761_code(DAC_X)!=30768 || ad5761_code(DAC_Y)!=30773 ||
        ad5761_code(DAC_BIAS)!=32440 || !channel_inside_rails(DAC_Z,z+1)) return false;
    trial.used=true;
    trial.origin=z;
    if (!input_ok() || !input_ok() || proto_capture_cancelled()) {
        trial.result="preflight-refused";
        return false;
    }
    trial.live=true;
    trial.start=trial.next=micros_u32();
    ad5761_write(DAC_Z,z+1);
    return true;
}

static void restore_mock(const char *why) {
    // A recorded return to the original command is not a verified retraction.
    ad5761_write(DAC_Z,trial.origin);
    trial.live=false;
    trial.elapsed=micros_u32()-trial.start;
    trial.result=why;
    monitor.count=monitor.index=0;
    if (why[0]!='t') operation_fault=true;
}

void fixture_poll(void) {
    if (!trial.live) { stm_engine_poll(); return; }
    // One outstanding mock pulse, no queued command is run during a pulse.
    uint32_t now=micros_u32();
    if (proto_capture_cancelled()) restore_mock("cancel");
    else if ((uint32_t)(now-trial.start)>=50000u) restore_mock("timeout-return");
    else if (time_reached(now,trial.next)) {
        trial.next=now+1000u;
        if (!input_ok()) restore_mock("adc-or-current");
    }
}
const char *fixture_reason(void) { return trial.result; }
uint32_t fixture_elapsed(void) { return trial.elapsed; }
