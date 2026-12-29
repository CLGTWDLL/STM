/* Test the PC-only proposed state machine using the same in-memory peripherals. */
#define stm_engine_poll fixture_poll
#define PROPOSED_FIXTURE
#include "engine_test.c"
#undef main
#undef stm_engine_poll
extern bool fixture_pulse(bool isolated_mock);
extern const char *fixture_reason(void);
extern uint32_t fixture_elapsed(void);
int main(int argc, char **argv) {
    assert(argc==2);
    const char *test=argv[1];
    init_fixture();
    if (CASE("initial-high")) raw=31000;
    if (CASE("initial-bad")) raw=0;
    if (CASE("clock-wrap")) now_us=UINT32_MAX-24000;
    bool moved=fixture_pulse(!CASE("unknown-gap"));
    const char *why="timeout-return";
    if (CASE("initial-high") || CASE("initial-bad") || CASE("unknown-gap")) {
        assert(!moved && ad5761_code(DAC_Z)==INITIAL);
        why=CASE("unknown-gap")?"isolation-required":"preflight-refused";
    } else {
        assert(moved && ad5761_code(DAC_Z)==TRIAL);
        assert(!fixture_pulse(true));
        if (CASE("over-current")) {raw=31000;why="adc-or-current";}
        else if (CASE("negative-over")) {raw=34200;why="adc-or-current";}
        else if (CASE("rail-zero")) {raw=0;why="adc-or-current";}
        else if (CASE("range-error")) {wrong_range=true;why="adc-or-current";}
        else if (CASE("disconnect")) {proto_usb_link(false);why="cancel";}
        else if (CASE("close-port")) {proto_usb_host_closed();why="cancel";}
        else if (CASE("stop")) {enqueue(CMD_STOP,NULL,0);why="cancel";}
        else if (CASE("no-host")) block_tx=true;
        else if (!CASE("normal-return") && !CASE("clock-wrap"))return 5;
        advance(600000);
        assert(!fixture_pulse(true));
    }
    const char *result=fixture_reason();
    if (CASE("unknown-gap")) { assert(!result); result="isolation-required"; }
    assert(result && !strcmp(result,why));
    assert(ad5761_code(DAC_Z)==INITIAL && !stepper_running() && !stepper_position());
    assert(ad5761_code(DAC_X)==30768 && ad5761_code(DAC_Y)==30773 && ad5761_code(DAC_BIAS)==32440);
    assert(fixture_elapsed()<52000);
    printf("{\"case\":\"%s\",\"model\":\"proposed, PC only\",\"stepped\":%s,"
           "\"reason\":\"%s\",\"final_z\":%u,\"mock_duration_us\":%u}\n",test,
           moved?"true":"false",result,ad5761_code(DAC_Z),fixture_elapsed());
    return 0;
}
