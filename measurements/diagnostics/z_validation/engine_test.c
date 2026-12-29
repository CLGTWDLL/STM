/* Only for PC tests. All registers, USB and converters are in-memory project mocks.
 * The code under test is the unmodified H2 controller core. */
#if !defined(XTALK_TEST) || !defined(PA4_TEST) || defined(__arm__) || defined(__thumb__)
#error Host fixture only
#endif
#define main stock_test_main
#include "approach_test.c"
#undef main

enum { INITIAL = 40000, TRIAL = INITIAL+1 };

static void init_fixture(void) {
    stm_engine_init();
    proto_usb_link(true);
    poll_after(0);
    advance(50000);
    enqueue(CMD_PING,NULL,0); advance(2000);
    assert(pong_minor==9);
    one(CMD_SET_ADC_RANGE,3,ERR_OK);
    advance(20000);
    uint8_t coords[8];
    write_le16(coords,30768); write_le16(coords+2,30773);
    write_le16(coords+4,INITIAL); write_le16(coords+6,32440);
    command(CMD_DAC_SET_ALL,coords,8,ERR_OK);
    enhanced=true;
    command(CMD_SET_STREAM,(uint8_t[]){2,97,0},3,ERR_OK);
    advance(50000);
    assert(telemetry[14]==25 && telemetry[19]==0 && read_le16(telemetry+8)==INITIAL);
}

#ifndef PROPOSED_FIXTURE
int main(int argc,char **argv) {
    assert(argc==2);
    const char *test=argv[1];
    init_fixture();
    unsigned frames=frame_count;
    /* The first frame confirms a new Z instruction, not actual displacement. */
    command(CMD_DAC_SET_ONE,(uint8_t[]){DAC_Z,TRIAL&255,TRIAL>>8},3,ERR_OK);
    assert(ad5761_code(DAC_Z)==TRIAL);
    if (CASE("over-current")) raw=31000;
    else if (CASE("rail-zero")) raw=0;
    else if (CASE("range-error")) wrong_range=true;
    else if (CASE("disconnect")) proto_usb_link(false);
    else if (CASE("close-port")) proto_usb_host_closed();
    else if (CASE("stop")) command(CMD_STOP,NULL,0,ERR_OK);
    else if (CASE("no-host")) block_tx=true;
    else if (CASE("normal-return")) {
        advance(60000);
        assert(read_le16(telemetry+8)==TRIAL);
        command(CMD_DAC_SET_ONE,(uint8_t[]){DAC_Z,INITIAL&255,INITIAL>>8},3,ERR_OK);
    } else return 5;
    advance(600000);
    assert(ad5761_code(DAC_X)==30768 && ad5761_code(DAC_Y)==30773);
    assert(ad5761_code(DAC_BIAS)==32440 && stepper_position()==0 && !stepper_running());
    if (CASE("over-current") || CASE("rail-zero")) assert(read_le16(telemetry+12)==raw);
    if (CASE("disconnect")) assert(!proto_usb_connected());
    if (CASE("close-port")) assert(frame_count==frames && proto_usb_connected());
    printf("{\"case\":\"%s\",\"model\":\"unmodified engine on mock peripherals\","
           "\"start_z\":%u,\"requested_z\":%u,\"final_z\":%u,\"frames_after_request\":%u,"
           "\"raw_input\":%u,\"usb_connected\":%s,\"state_last_sent\":%u,"
           "\"restored\":%s,\"host_return_requested\":%s}\n",
           test,INITIAL,TRIAL,ad5761_code(DAC_Z),frame_count-frames,raw,
           proto_usb_connected()?"true":"false",telemetry[19],
           ad5761_code(DAC_Z)==INITIAL?"true":"false",CASE("normal-return")?"true":"false");
    return 0;
}
#endif
