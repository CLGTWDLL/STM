/* Native peripheral fixture adapted from Edmounds/xinhao_control engine_host. */
/* Native test fixture: actual firmware from USB RX through the engine to USB TX.
   The clock and bus peripherals live entirely in memory. */
#include <assert.h>
#include <stdio.h>
#include <string.h>

#include "board_pins.h"
#include "drv_adc.h"
#include "drv_ad5761.h"
#include "drv_stepper.h"
#include "dwt_delay.h"
#include "proto_usb.h"
#include "stm_engine.h"
#include "usbd_cdc_if.h"

static uint16_t expected_retract_z = 10000;

void test_pa4_code(uint16_t code) { assert(!code); }
uint32_t xtalk_test_frame(unsigned ch, unsigned i) { (void)ch; (void)i; assert(false); return 0; }
GPIO_TypeDef mock_ports[7];
static uint32_t now_us;
static bool cs_high, rvs_low, rvs_high, wrong_range, ignore_range, bad_padding, dac_alert_low;

static uint32_t reply;
static uint16_t pattern[16], pixel[2], point[2];
static unsigned pattern_count, cursor, frame_count, pixel_count, point_count;
static bool enhanced, block_tx, trace_dac;
static unsigned dac_count;
static uint32_t dac_words[16], dac_select[16];

/* Observe the last GPIOE BSRR write at each delay. The driver places SDI
   before each falling clock edge. A broadcast exposes only its last SYNC. */
static void trace_gpioe(void)
{
    static uint32_t word, selected;
    static unsigned bits;
    static bool data;
    uint32_t reg = GPIOE->BSRR;
    GPIOE->BSRR = 0;
    if (!reg) return;
    if (reg == GPIO_PIN_14 || reg == (uint32_t)GPIO_PIN_14 << 16) {
        data = reg == GPIO_PIN_14;
    } else if (reg == (uint32_t)GPIO_PIN_15 << 16) {
        assert(selected && bits < 24);
        word = (word << 1) | data;
        ++bits;
    } else if (reg >> 16) {
        assert(!selected);
        selected = reg >> 16;
    } else {
        assert(selected == reg && bits == 24 && dac_count < 16);
        dac_words[dac_count] = word;
        dac_select[dac_count++] = selected;
        bits = word = selected = 0;
    }
}

static bool reading;
static uint16_t regs[256], raw = 0x8000;

uint32_t micros_u32(void) { return now_us++; }
uint32_t HAL_GetTick(void) { return now_us / 1000; }

void HAL_GPIO_WritePin(GPIO_TypeDef *port, uint16_t pin, GPIO_PinState state)
{
    if (port == ADC_CS_GPIO_Port && pin == ADC_CS_Pin) {
        cs_high = state == GPIO_PIN_SET;
        port->BSRR = 0; /* Discard the last write to the write-only register. */
    }
}

GPIO_PinState HAL_GPIO_ReadPin(GPIO_TypeDef *port, uint16_t pin)
{
    if (port == DAC_ALERT_GPIO_Port && pin == DAC_ALERT_Pin) {
        return dac_alert_low ? GPIO_PIN_RESET : GPIO_PIN_SET;
    }
    assert(port == ADC_RVS_GPIO_Port && pin == ADC_RVS_Pin);
    return rvs_high || (cs_high && !rvs_low) ? GPIO_PIN_SET : GPIO_PIN_RESET;
}

/* ADS8685 SBAS633E tables 7-5 to 7-7: a READ_HWORD returns on the next frame. */
static uint32_t sdo_word(void)
{
    if (reading) return reply;
    unsigned range = regs[0x14] ^ (wrong_range ? 1u : 0u);
    uint16_t code = pattern_count ? pattern[cursor++ % pattern_count] : raw;
    return ((uint32_t)code << 16) | (range << 12) | ((regs[0x20] & 0xc000u) >> 4) | bad_padding;
}

static void sdi_word(uint32_t word)
{
    uint8_t addr = (uint8_t)(word >> 16);
    reading = false;
    switch (word >> 24) {
    case 0xd0:
        if (!(ignore_range && addr == 0x14)) regs[addr] = (uint16_t)word;
        break;
    case 0xc8:
        reading = true;
        reply = (uint32_t)regs[addr] << 16;
        break;
    default: assert(word == 0);
    }
}


void delay_us(uint32_t us)
{
    now_us += us;
    if (trace_dac) trace_gpioe();
    /* PB2/PB0 share GPIOB, PF12/PF14 share GPIOF. Sample the last BSRR
       write on each delay in the bit-banged driver, at each SCK rising edge. */
    static uint32_t tx, rx;
    static unsigned bits;
    if (ADC_CS_GPIO_Port->BSRR == (uint32_t)ADC_CS_Pin << 16) {
        cs_high = false;
        tx = bits = 0;
        rx = sdo_word();
    } else if (!cs_high && ADC_CS_GPIO_Port->BSRR == ADC_CS_Pin) {
        assert(bits == 32);
        sdi_word(tx);
        cs_high = true;
        ADC_CS_GPIO_Port->BSRR = 0;
    } else if (!cs_high && ADC_SCK_GPIO_Port->BSRR == ADC_SCK_Pin) {
        tx = (tx << 1) | (ADC_MOSI_GPIO_Port->BSRR == ADC_MOSI_Pin);
        ADC_MISO_GPIO_Port->IDR = (rx >> 31) ? ADC_MISO_Pin : 0;
        rx <<= 1;
        ++bits;
    }
}


static uint8_t seq, ack_seq, ack_type, ack_err, telemetry[26], status[26];
static uint8_t pong_minor;
uint8_t CDC_Transmit_HS(uint8_t *buf, uint16_t length)
{
    if (block_tx) return 1;
    assert(length == buf[2]+5 && crc16_ccitt(buf+2,length-4)==read_le16(buf+length-2));
    if(buf[3]==EVT_ACK) { ack_seq=buf[4]; ack_type=buf[5]; ack_err=buf[6]; }
    if(buf[3]==EVT_PONG) {
        assert(length==14 && buf[5]==1 && buf[7]==2);
        pong_minor=buf[6];
    }
    if(buf[3]==EVT_TELEMETRY) {
        assert(length == (enhanced ? 33 : 29));
        memcpy(telemetry,buf+5,length-7);
        ++frame_count;
    }
    if(buf[3]==EVT_SCAN_LINE && buf[10] && buf[9]==2) {
        pixel_count = 2;
        pixel[0] = read_le16(buf+11);
        pixel[1] = read_le16(buf+13);
    }
    if(buf[3]==EVT_IV_CHUNK && buf[7]==2) {
        point_count = 2;
        point[0] = read_le16(buf+10);
        point[1] = read_le16(buf+14);
    }
    if(buf[3]==EVT_APPROACH_STATUS) { assert(length==33); memcpy(status,buf+5,26); }
    proto_usb_tx_complete();
    return USBD_OK;
}

static void poll_after(unsigned us)
{
    now_us += us;
    stm_engine_poll();
}

static void enqueue(uint8_t type, const uint8_t *payload, uint8_t n)
{
    uint8_t frame[245] = {0xaa, 0x55, (uint8_t)(n + 2), type, ++seq};
    assert(n <= PROTO_MAX_PAYLOAD);
    if (n) memcpy(frame + 5, payload, n);
    write_le16(frame + 5 + n, crc16_ccitt(frame + 2, n + 3));
    proto_usb_rx(frame, n + 7);
}

static void command(uint8_t type, const uint8_t *payload, uint8_t n, uint8_t expected)
{
    enqueue(type, payload, n);
    for (unsigned i = 0; i < 2000 && ack_seq != seq; ++i) poll_after(10);
    if (ack_seq != seq || ack_type != type || ack_err != expected) {
        fprintf(stderr, "cmd %02x seq %u expected %u, got %02x seq %u err %u\n",
                type, seq, expected, ack_type, ack_seq, ack_err);
        assert(false);
    }
}

static void one(uint8_t type, uint8_t value, uint8_t expected)
{
    command(type, &value, 1, expected);
}


static void advance(uint32_t duration)
{
    uint32_t start = now_us;
    while (now_us-start < duration) poll_after(10);
}

static void set_ctrl_cfg(int8_t z_pol, uint16_t z_min, uint16_t z_max, uint8_t flags, uint8_t expected)
{
    uint8_t cfg[6] = { (uint8_t)z_pol, 0, 0, 0, 0, flags };
    write_le16(cfg + 1, z_min);
    write_le16(cfg + 3, z_max);
    command(CMD_SET_CTRL_CFG, cfg, 6, expected);
    if (expected == ERR_OK) {
        expected_retract_z = z_pol > 0 ? z_min : z_max;
    }
}

static void expect_stop(unsigned reason, int pos)
{
    advance(60000);
    if (telemetry[19]!=7) fprintf(stderr, "actual state=%d stage=%d Z=%u\n", telemetry[19], status[0], ad5761_code(DAC_Z));
    assert(telemetry[19] == 7 && status[0] == 9 && status[1] == reason);
    assert(!stepper_running() && stepper_position() == pos && ad5761_code(DAC_Z) == expected_retract_z);
    assert(read_le32(status+2) == (unsigned)(pos<0 ? -pos : pos));
    assert(ad5761_code(DAC_BIAS)==0x7f5c);
}

int main(int argc, char **argv)
{
    assert(argc==2);
    const char *test=argv[1];
#define CASE(name) (!strcmp(test,name))
    stm_engine_init();
    proto_usb_link(true);
    poll_after(0);
    advance(50000);
    enqueue(CMD_PING,NULL,0);
    advance(1000);
    assert(pong_minor==9);
    command(CMD_SET_STREAM,(uint8_t[]){1,50,0},3,ERR_OK);
    command(CMD_DAC_SET_ONE,(uint8_t[]){DAC_BIAS,0x5c,0x7f},3,ERR_OK);
    uint8_t p[25]={0xf5,0x7e,1,0,4,0,0,0};
    float gains[3]={.05f,.02f,.001f};
    memcpy(p+8,gains,12);
    p[20]=CASE("negative") ? 255 : 1;
    write_le16(p+21,CASE("negative") ? 27 : 15);
    write_le16(p+23,3000);

    if (CASE("default-feed")) {
        /* Windows default timing, negative feed, quiet ADC. Exercise both builds. */
        p[20] = 255;
        uint32_t start = now_us;
        command(CMD_APPROACH_START,p,25,ERR_OK);
        bool reached_end = false;
        uint32_t issued = 0;
        while (!stepper_position() && now_us-start < 10000000u) {
            /* stepper_poll runs at poll entry, before ADC reads advance the mock clock. */
            issued = now_us + 10;
            poll_after(10);
            if (ad5761_code(DAC_Z) == 50000) reached_end = true;
        }
        assert(reached_end && stepper_running() && stepper_position() == -1);
        assert(ad5761_code(DAC_Z) == 10000);
        uint32_t released = 0;
        while (stepper_running() && now_us-issued < 20000u) {
            released = now_us + 10;
            poll_after(10);
        }
        uint32_t dwell = released-issued;
        assert(!stepper_running() && dwell >= 15000u && dwell < 15500u);
        advance(30000);
        assert(stepper_position() == -1 && read_le32(status+2) == 1 && read_le32(status+6) == 4);
        printf("v1.9 first step after %u us, dwell %u us, position -1, sent 1/4 ",issued-start,dwell);
        return 0;
    }

    if (CASE("calibration")) {
        const uint16_t limits[] = {800,960,1600,1920};
        const unsigned correction[] = {1,1,2,2};
        for (unsigned r=0; r<4; ++r) {
            raw=32768;
            one(CMD_SELF_TEST,1,ERR_OK);
            advance(50000);
            one(CMD_SET_ADC_RANGE,r,ERR_OK);
            uint8_t pid[17]={0};
            memcpy(pid,gains,12);
            pid[14]=1;
            write_le16(pid+15,3000);
            write_le16(pid+12,32769);
            command(CMD_PID_CFG,pid,17,ERR_BAD_ARG);
            write_le16(pid+12,33035);
            command(CMD_DAC_SET_ONE,(uint8_t[]){DAC_Z,0,128},3,ERR_OK);
            raw=33035-correction[r];
            command(CMD_PID_CFG,pid,17,ERR_OK);
            advance(60000);
            assert(ad5761_code(DAC_Z)==32768 && telemetry[19]==4);
            /* One code below the nominal trip, over the calibrated limit. */
            raw=32768+limits[r]-1;
            expect_stop(5,0);
        }
        return 0;
    }

    if (CASE("cfg-validation")) {
        set_ctrl_cfg(0, 10000, 50000, 7, ERR_BAD_ARG);
        set_ctrl_cfg(2, 10000, 50000, 7, ERR_BAD_ARG);
        set_ctrl_cfg(1, 50000, 50000, 7, ERR_BAD_ARG);
        set_ctrl_cfg(1, 50001, 50000, 7, ERR_BAD_ARG);
        set_ctrl_cfg(1, 10000, 50000, 16, ERR_BAD_ARG);
        set_ctrl_cfg(-1, 5000, 60000, 15, ERR_OK);
        return 0;
    }

    if (CASE("dac-alert")) {
        /* Enable DAC_ALERT (bit 3) on PG1, start approach, then drop PG1 LOW -> immediate fault & retract! */
        set_ctrl_cfg(1, 10000, 50000, 15, ERR_OK);
        command(CMD_APPROACH_START, p, 25, ERR_OK);
        advance(25000);
        dac_alert_low = true;
        expect_stop(14, 0);
        assert((telemetry[14] & 0x80u) != 0);
        return 0;
    }

    if (CASE("z-neg-approach")) {
        /* Z decreases toward sample (-1): retract is 50000, extend is 10000. */
        set_ctrl_cfg(-1, 10000, 50000, 7, ERR_OK);
        command(CMD_APPROACH_START, p, 25, ERR_OK);
        advance(20000);
        assert(ad5761_code(DAC_Z) == 50000);
        /* Wait for baseline (41 samples) to finish and coarse search to move downward */
        advance(210000);
        assert(telemetry[19] == 3 && ad5761_code(DAC_Z) < 50000 && ad5761_code(DAC_Z) > 10000);
        /* Trigger hit -> confirm (12 samples * 2.5 ms) -> lock PID + telemetry */
        raw = 33060;
        advance(120000);
        assert(telemetry[19] == 4 && status[0] == 8);
        /* Overcurrent fault must retract safely to z_max (50000)! */
        raw = 33600;
        expect_stop(5, 0);
        return 0;
    }

    if (CASE("z-neg-pid")) {
        /* With z_polarity = -1, current < target must DECREASE Z; current > target must INCREASE Z. */
        set_ctrl_cfg(-1, 10000, 50000, 0, ERR_OK);
        uint8_t pid[17] = {0};
        memcpy(pid, gains, 12);
        write_le16(pid + 12, 33035);
        pid[14] = 1; write_le16(pid + 15, 3000);
        command(CMD_DAC_SET_ONE, (uint8_t[]){DAC_Z, 0, 128}, 3, ERR_OK);
        raw = 33034;
        command(CMD_PID_CFG, pid, 17, ERR_OK);
        advance(20000);
        assert(telemetry[19] == 4);
        /* Drop current below target -> Z must decrease toward 10000 (approach sample) */
        raw = 32820;
        advance(40000);
        uint16_t z_low_i = ad5761_code(DAC_Z);
        assert(z_low_i < 32768);
        /* Raise current above target -> Z must increase back toward 50000 (retract away) */
        raw = 33400;
        advance(80000);
        assert(ad5761_code(DAC_Z) > z_low_i);
        /* Trip overcurrent -> retract to z_max (50000) */
        raw = 33600;
        expect_stop(5, 0);
        return 0;
    }

    if (!strncmp(test, "cfg-relaxed-", 12)) {
        /* Runtime equivalent of former LAB mode: full Z 0..65535, optional checks off. */
        set_ctrl_cfg(1, 0, 65535, 0, ERR_OK);
        if (CASE("cfg-relaxed-rails")) {
            command(CMD_DAC_SET_ONE,(uint8_t[]){DAC_X,0,0xc0},3,ERR_OK);
            command(CMD_APPROACH_START,p,25,ERR_BAD_ARG);
            assert(!stepper_running() && ad5761_code(DAC_Z)==32768);
            return 0;
        }
        if (CASE("cfg-relaxed-pid")) {
            uint8_t pid[17]={0};
            memcpy(pid,gains,12);
            write_le16(pid+12,32768-267);
            pid[14]=1; write_le16(pid+15,3000);
            command(CMD_DAC_SET_ONE,(uint8_t[]){DAC_Z,0,0xf0},3,ERR_OK);
            raw=32768-267;
            command(CMD_PID_CFG,pid,17,ERR_OK);
            advance(40000);
            assert(telemetry[19]==4 && ad5761_code(DAC_Z)>50000);
            raw=32768;
            advance(700000);
            assert(telemetry[19]==4 && ad5761_code(DAC_Z)==65535);
            raw=33600;
            expect_stop(5,0);
            return 0;
        }
        if (CASE("cfg-relaxed-offset")) raw = 32955;
        command(CMD_APPROACH_START,p,25,ERR_OK);
        advance(20000);
        assert(ad5761_code(DAC_Z)==0);
        if (CASE("cfg-relaxed-adc")) { raw=65535; expect_stop(3,0); return 0; }
        if (CASE("cfg-relaxed-trip")) { raw=33600; expect_stop(5,0); return 0; }
        if (CASE("cfg-relaxed-run")) { raw=33050; advance(40000); raw=32768; }
        advance(210000);
        assert(telemetry[19]==3 && status[22]==41 && !stepper_position());
        assert(ad5761_code(DAC_Z)>0 && ad5761_code(DAC_Z)<10000);
        if (CASE("cfg-relaxed-offset")) { assert(read_le16(status+10)==32955); return 0; }
        if (CASE("cfg-relaxed-run")) return 0;
        if (CASE("cfg-relaxed-range")) {
            for (unsigned i=0; i<5000 && ad5761_code(DAC_Z)!=65535; ++i) advance(1000);
            assert(ad5761_code(DAC_Z)==65535 && !stepper_position());
            return 0;
        }
        assert(CASE("cfg-relaxed-flip"));
        raw=33060;
        for (unsigned i=0; i<5000 && status[0]!=4; ++i) poll_after(10);
        assert(status[0]==4);
        raw=32100;
        advance(80000);
        assert(telemetry[19]==4 && status[0]==8);
        raw=32768;
        advance(700000);
        assert(telemetry[19]==4 && !stepper_position());
        raw=33600;
        expect_stop(5,0);
        return 0;
    }

    if (CASE("xyz") || CASE("xyz-queue")) {
        enhanced = true;
        command(CMD_SET_STREAM,(uint8_t[]){2,50,0},3,ERR_OK);
        advance(25000);
        GPIOE->BSRR = 0;
        trace_dac = true;
        if (CASE("xyz-queue")) {
            trace_dac = false;
            uint8_t single[] = {DAC_Z,0x66,0x86};
            uint8_t multi[] = {0,0x90,0,0x81,0,0x88,0,0x80};
            uint8_t wave[] = {DAC_Y,3,100,0,200,0,0,0};
            uint8_t off[] = {DAC_Y,0,0,0,0,0,0,0};
            const struct { uint8_t op, size; uint8_t *data; } cases[] = {
                {CMD_DAC_SET_ONE,3,single}, {CMD_DAC_SET_ALL,8,multi},
                {CMD_DAC_WAVE_CFG,8,wave}, {CMD_DAC_WAVE_CFG,8,off},
                {CMD_DAC_WAVE_CFG,8,wave}, {CMD_STOP,0,NULL}
            };
            for (unsigned idx=0; idx<sizeof cases/sizeof cases[0]; ++idx) {
                advance(25000);
                /* Leave room for an ACK but not a telemetry event. */
                block_tx = true;
                while (proto_tx_free() > 8)
                    assert(proto_send(EVT_ACK, 0, (uint8_t[]){CMD_PING, ERR_OK}, 2));
                advance(21000);
                enqueue(cases[idx].op, cases[idx].data, cases[idx].size);
                poll_after(10);
                block_tx = false;
                unsigned before = frame_count;
                for (int k=0; k<4000 && before==frame_count; ++k) poll_after(10);
                assert(ack_seq==seq && ack_err==ERR_OK && frame_count>before);
                if (idx==0) assert(read_le16(telemetry+8)==0x8666);
                if (idx==1) assert(!memcmp(telemetry+4, multi, 8));
                assert(telemetry[19] == (idx==2 || idx==4 ? 2 : 0));
            }
            return 0;
        }
        /* Exact payloads from the three Windows buttons: +1, -2, +0.5 V. */
        uint16_t pins[] = {GPIO_PIN_12, GPIO_PIN_8, GPIO_PIN_10, GPIO_PIN_7};
        uint16_t values[] = {0x8ccd, 0x6666, 0x8666};
        uint16_t expected[] = {0x8000, 0x8000, 0x8000, 0x7f5c};
        for (unsigned ch=0; ch<3; ++ch) {
            uint8_t one[] = {ch,0,0};
            write_le16(one+1,values[ch]);
            command(CMD_DAC_SET_ONE,one,3,ERR_OK);
            advance(24000);
            expected[ch] = values[ch];
            assert(dac_count==ch+1 && dac_select[ch]==pins[ch]);
            assert(dac_words[ch]==(0x030000u|values[ch]));
            for (unsigned i=0; i<4; ++i)
                assert(read_le16(telemetry+4+2*i)==expected[i]);
        }
        uint8_t all[] = {0x00,0x70,0x00,0x90,0x00,0x88,0x5c,0x7f};
        command(CMD_DAC_SET_ALL,all,8,ERR_OK);
        advance(25000);
        assert(dac_count==8 && dac_words[7]==0x020000u);
        for (unsigned ch=0; ch<4; ++ch) {
            assert(dac_select[3+ch]==pins[ch]);
            assert(dac_words[3+ch]==(0x010000u|read_le16(all+2*ch)));
            assert(read_le16(telemetry+4+2*ch)==read_le16(all+2*ch));
        }
        command(CMD_DAC_SET_ONE,(uint8_t[]){4,0,128},3,ERR_BAD_ARG);
        assert(dac_count==8);
        return 0;
    }

    if (CASE("monitor")) {
        enhanced=true;
        command(CMD_SET_STREAM,(uint8_t[]){2,50,0},3,ERR_OK);
        advance(25000);
        assert(read_le32(telemetry+22)==(32768u<<16));
        unsigned n=frame_count;
        raw=33100;
        advance(1000);
        raw=32768;
        while (n==frame_count) poll_after(10);
        assert(read_le32(telemetry+22)==(32768u<<16));
        n=frame_count;
        raw=32900;
        while (n==frame_count) poll_after(10);
        assert(read_le32(telemetry+22)==(32900u<<16));
        raw=0;
        advance(2000);
        raw=32900;
        n=frame_count;
        while (n==frame_count) poll_after(10);
        assert(read_le16(telemetry+12)==0);
        n=frame_count;
        while (n==frame_count) poll_after(10);
        assert(read_le32(telemetry+22)==(32900u<<16));
        advance(15000);
        raw=32760;
        command(CMD_DAC_SET_ONE,(uint8_t[]){DAC_BIAS,0x40,0x7f},3,ERR_OK);
        advance(7000);
        assert(read_le32(telemetry+22)==(32760u<<16));
        return 0;
    }
    if (CASE("pixel") || CASE("iv-clean") || CASE("pixel-bad")) {
        /* Each group starts with a discarded pipeline word. One large
           impulse in the first point, genuine step at the second point. */
        uint16_t series[] = {0,32768,32767,33300,32769,0,33100,33100,33101,33099};
        memcpy(pattern,series,sizeof series);
        pattern_count=10;
        if (CASE("pixel-bad")) pattern[3]=65535;
        if (CASE("iv-clean")) {
            uint8_t sweep[]={0x5c,0x7f,0x5d,0x7f,1,0,1,0};
            command(CMD_IV_START,sweep,8,ERR_OK);
        } else {
            uint8_t raster[]={0,128,0,128,1,0,0,128,1,128,2,0,1,0};
            command(CMD_SCAN_START,raster,14,ERR_OK);
        }
        advance(12000);
        if (CASE("pixel-bad")) {
            pattern_count=0;
            advance(50000);
            assert(!pixel_count && telemetry[19]==7);
        } else if (CASE("iv-clean")) {
            assert(point_count==2 && point[0]==32769 && point[1]==33100);
        } else {
            assert(pixel_count==2 && pixel[0]==32769 && pixel[1]==33100);
        }
        return 0;
    }
    if (CASE("pid-clean") || CASE("pid-impulse")) {
        uint8_t pid[17]={0};
        memcpy(pid,gains,12);
        write_le16(pid+12,33035);
        pid[14]=1; write_le16(pid+15,3000);
        /* Range B: 33034 + 1.420 counts rounds to the nominal 33035 target. */
        raw=33034;
        command(CMD_PID_CFG,pid,17,ERR_OK);
        enhanced=true;
        command(CMD_SET_STREAM,(uint8_t[]){2,50,0},3,ERR_OK);
        uint16_t series[] = {0,33034,33034,33034,33250};
        memcpy(pattern,series,sizeof series);
        pattern_count=5;
        if (CASE("pid-impulse")) {
            pattern[4]=33568;
            expect_stop(5,0);
        } else {
            advance(60000);
            assert(telemetry[19]==4 && read_le16(telemetry+12)==33250);
            assert(read_le32(telemetry+22)==(33034u<<16));
            assert(ad5761_code(DAC_Z)==32768);
            assert(cursor>=5*54 && cursor<=5*61);
        }
        return 0;
    }
    if (CASE("bounds")) {
        p[20]=0; command(CMD_APPROACH_START,p,25,ERR_BAD_ARG);
        p[20]=1;
        write_le16(p+21,4); command(CMD_APPROACH_START,p,25,ERR_BAD_ARG);
        write_le16(p+21,51); command(CMD_APPROACH_START,p,25,ERR_BAD_ARG);
        write_le16(p+21,15);
        write_le16(p+23,5001); command(CMD_APPROACH_START,p,25,ERR_BAD_ARG);
        write_le16(p+23,1000); command(CMD_APPROACH_START,p,25,ERR_BAD_ARG);
        assert(!stepper_position() && ad5761_code(DAC_Z)==32768);
        return 0;
    }
    if (CASE("pid-trips")) {
        const uint16_t codes[]={800,960,1600,1920};
        for (unsigned r=0; r<4; r++) {
            raw=32768;
            one(CMD_SELF_TEST,1,ERR_OK);
            advance(50000);
            one(CMD_SET_ADC_RANGE,r,ERR_OK);
            uint8_t pid[17]={0};
            memcpy(pid,gains,12);
            write_le16(pid+12,32768-codes[r]/3);
            pid[14]=1; write_le16(pid+15,3000);
            command(CMD_PID_CFG,pid,17,ERR_OK);
            raw=32768-codes[r];
            expect_stop(5,0);
        }
        return 0;
    }
    if (CASE("offset")) raw=32955;
    command(CMD_APPROACH_START,p,25,ERR_OK);
    if (CASE("search-noise")) {
        /* Baseline and the whole search stay below the target; repeated
           noise must neither abort nor lock. */
        for (unsigned i=0; i<800000; ++i) {
            raw = 32768 + ((i % 200) < 100 ? 80 : -80);
            poll_after(10);
        }
        raw = 32768;
        advance(100000);
        assert(telemetry[19]==0 && status[0]==9 && status[1]==2);
        assert(!stepper_running() && stepper_position()==4 && ad5761_code(DAC_Z)==10000);
        return 0;
    }
    if (CASE("offset")) {
        advance(180000); expect_stop(10,0);
        assert(status[22]==41 && read_le16(status+10)==32955 && read_le16(status+12)==32955);
        return 0;
    }
    if (CASE("base-trip") || CASE("base-target")) {
        advance(20000);
        raw=CASE("base-trip") ? 33600 : 33050;
        expect_stop(CASE("base-trip") ? 5 : 12,0);
        return 0;
    }
    if (CASE("tail-recover") || CASE("tail-trip") || CASE("noisy") || CASE("bimodal") ||
        CASE("strong-noise") || CASE("isolated") || CASE("burst") || CASE("tail")) {
        for (unsigned i=0;i<41;i++) {
            raw=32768;
            if(CASE("bimodal")) raw=i%2 ? 32810 : 32726;
            if(CASE("noisy")) raw=32768 + ((int)(i%3)-1)*42;
            if(CASE("strong-noise")) raw=i%2 ? 32848 : 32688;
            if ((CASE("isolated") && i==5) || (CASE("burst") && (i==6 || i==13 || i==19)) ||
                ((CASE("tail") || CASE("tail-recover") || CASE("tail-trip")) && i==40)) raw=32868;
            advance(3100);
        }
        if (CASE("tail-trip") || CASE("tail-recover")) {
            assert(!stepper_position() && ad5761_code(DAC_Z)==10000);
            raw = CASE("tail-trip") ? 33600 : 32768;
            if (CASE("tail-trip")) { expect_stop(5,0); return 0; }
            advance(8000);
            assert(!stepper_position() && ad5761_code(DAC_Z)==10000);
            advance(40000);
            assert(status[0]==2 && ad5761_code(DAC_Z)>10000 && !stepper_position());
            return 0;
        }
        if (CASE("noisy") || CASE("bimodal") || CASE("strong-noise") || CASE("burst") || CASE("tail")) {
            /* Baseline noise must raise averaging, not abort the search. */
            raw = 32768;
            advance(8000000);
            assert(telemetry[19]==0 && status[0]==9 && status[1]==2);
            assert(!stepper_running() && stepper_position()==4 && ad5761_code(DAC_Z)==10000);
            assert(status[22]==41);
            return 0;
        }
        advance(50000);
        assert(status[0]==2 && read_le16(status+10)==32768 && read_le16(status+14)==100 &&
               read_le16(status+16)==0 && status[23]==1 && !stepper_position());
        return 0;
    }
    advance(230000);
    assert(status[0]==2 && !stepper_position() && ad5761_code(DAC_Z)>10000);
    if (CASE("spike")) {
        /* A short target-level spike must not abort the search. */
        raw=33060; advance(10000); raw=32768;
        advance(60000);
        assert(telemetry[19]==3 && !stepper_position());
        advance(8000000);
        assert(telemetry[19]==0 && status[0]==9 && status[1]==2);
        assert(!stepper_running() && stepper_position()==4 && ad5761_code(DAC_Z)==10000);
        return 0;
    }
    if (CASE("confirm-noise")) {
        raw=33060; advance(20000);
        assert(telemetry[19]==3 && status[0]==4);
        raw=32768; advance(40000);
        assert(telemetry[19]==3 && status[0]!=9);
        raw=33060; advance(60000);
        assert(telemetry[19]==4 && status[0]==8);
        return 0;
    }
    if (CASE("fine")) {
        raw=32840; advance(60000); assert(status[0]==3);
        raw=33600; expect_stop(5,0); return 0;
    }
    if (CASE("single")) {
        raw=32840; advance(3500); raw=32768; advance(60000);
        assert(status[0]==2); return 0;
    }
    if (CASE("stable") || CASE("scan") || CASE("lost") || CASE("flip")) {
        uint16_t z=ad5761_code(DAC_Z);
        raw=33060; advance(20000);
        assert(telemetry[19]==3 && ad5761_code(DAC_Z)==z && !stepper_position());
        if(CASE("flip")) { raw=32476; expect_stop(7,0); return 0; }
        advance(50000); assert(telemetry[19]==4 && status[0]==8 && !stepper_position());
        if (CASE("scan")) {
            uint8_t scan[]={0xfc,0x7f,0xfd,0x7f,2,0,3,0x80,67,0x80,65,0,1,0};
            command(CMD_SCAN_START,scan,14,ERR_OK);
            advance(30000); assert(telemetry[19]==5);
        }
        if (CASE("lost")) {
            raw=32768; advance(700000); expect_stop(9,0);
        } else {
            raw=31968; expect_stop(5,0);
        }
        return 0;
    }
    if (CASE("adc")) { raw=65535; expect_stop(3,0); return 0; }
    if (CASE("budget") || CASE("budget-fault")) {
        if (CASE("budget-fault")) {
            for (int i=0; i<900000; i++) {
                poll_after(10);
                if (stepper_position()==4 && ad5761_code(DAC_Z)==50000) break;
            }
            assert(ad5761_code(DAC_Z)==50000 && stepper_position()==4);
            while (ad5761_code(DAC_Z)!=10000) poll_after(10);
            raw=33600;
            expect_stop(5,4);
            return 0;
        }
        advance(8000000);
        assert(telemetry[19]==0 && status[0]==9 && status[1]==2);
        assert(!stepper_running() && stepper_position()==4 && ad5761_code(DAC_Z)==10000);
        assert(read_le32(status+2)==4 && ad5761_code(DAC_BIAS)==0x7f5c);
        uint8_t raster[]={0,128,1,128,2,0,0,128,1,128,2,0,1,0};
        for (int n=0;n<2;n++) {
            command(CMD_SCAN_START,raster,14,ERR_OK);
            advance(100000);
            assert(telemetry[19]==0 && stepper_position()==4);
        }
        return 0;
    }
    unsigned start=0;
    for (unsigned i=0; i<200000 && !stepper_position(); i++) {
        start=now_us+10;
        poll_after(10);
    }
    int pos=CASE("negative") ? -1 : 1;
    assert(stepper_running() && stepper_position()==pos);
    if(CASE("hold-trip")) { raw=33600; expect_stop(5,1); return 0; }
    if(CASE("stop")) {
        command(CMD_STOP,NULL,0,ERR_OK);
        advance(2000000);
        assert(!stepper_running() && stepper_position()==1 && status[1]==1 && telemetry[19]==0);
        return 0;
    }
    if(CASE("usb")) {
        proto_usb_host_closed(); advance(2000000);
        assert(!stepper_running() && stepper_position()==1);
        return 0;
    }
    assert(CASE("negative") || CASE("positive"));
    while(stepper_running() && now_us-start<60000) poll_after(10);
    unsigned hold=now_us-start, goal=1000u*read_le16(p+21);
    assert(hold>=goal && hold<goal+500 && stepper_position()==pos);
    printf("hold %u us, position %d ",hold,pos);
    return 0;
}
