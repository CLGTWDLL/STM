/* PC-only tests. The mock HAL and USB link are the project's native fixture.
 * Real H2 command decoder, scheduler, and stepper driver are compiled separately. */
#if defined(__arm__) || defined(__thumb__) || defined(NDEBUG) || !defined(XTALK_TEST) || !defined(PA4_TEST)
#error Native assertions and in-memory peripherals required
#endif
#define main stock_test_main
#include "approach_test.c"
#undef main

enum { HOLD_US = 15000 };
static const uint16_t fixed_dac[] = {30768, 30773, 40000, 32440};

static void stream_on(void) {
    enhanced = true;
    command(CMD_SET_STREAM, (uint8_t[]){2, 97, 0}, 3, ERR_OK);
}

static void confirm_idle(int pos) {
    unsigned before = frame_count;
    advance(40000);
    assert(frame_count >= before+3);
    assert(!stepper_running() && stepper_position() == pos);
    assert(telemetry[19] == 0 && telemetry[14] == 25 && telemetry[21] == 0);
    assert((int32_t)read_le32(telemetry+15) == pos);
    for (unsigned i = 0; i < 4; ++i) {
        assert(ad5761_code(i) == fixed_dac[i]);
        assert(read_le16(telemetry+4+2*i) == fixed_dac[i]);
    }
}

static void setup(void) {
    stm_engine_init();
    proto_usb_link(true);
    poll_after(0);
    advance(50000);
    enqueue(CMD_PING, NULL, 0);
    advance(2000);
    assert(pong_minor == 9);
    one(CMD_SET_ADC_RANGE, 3, ERR_OK);
    advance(20000);
    uint8_t codes[8];
    for (unsigned i = 0; i < 4; ++i) write_le16(codes+2*i, fixed_dac[i]);
    command(CMD_DAC_SET_ALL, codes, sizeof codes, ERR_OK);
    stream_on();
    confirm_idle(0);
}

static void queue_step(int dir) {
    assert(dir == 1 || dir == -1);
    uint8_t p[6];
    write_le32(p, (uint32_t)dir);
    write_le16(p+4, HOLD_US);
    enqueue(CMD_MOTOR_MOVE, p, sizeof p);
}

static void await_move_ack(uint8_t result) {
    for (unsigned i = 0; i < 150 && ack_seq != seq; ++i) poll_after(10);
    assert(ack_seq == seq && ack_type == CMD_MOTOR_MOVE && ack_err == result);
}

static void cut_link(bool dtr) {
    if (dtr) proto_usb_host_closed();
    else proto_usb_link(false);
    poll_after(10);
    assert(!stepper_running() && proto_usb_connected() == dtr);
}

/* The fixture retains only the last BSRR write per port. IN2 is visible on
 * GPIOD. ADC SCK overwrites the last GPIOF write, hiding IN4. Neither port
 * provides winding current, direction, or mechanical travel measurements. */
static void check_stopped(int pos) {
    assert(!stepper_running() && stepper_position() == pos);
    assert(MOTOR_IN2_GPIO_Port->BSRR == (uint32_t)MOTOR_IN2_Pin << 16);
}

static unsigned complete_hold(uint32_t issued, int pos, bool see_motor) {
    unsigned before = frame_count;
    bool observed = false;
    while (stepper_running()) {
        assert(now_us-issued < 20000 && stepper_position() == pos);
        poll_after(10);
        if (frame_count > before && telemetry[19] == 1) {
            assert((int32_t)read_le32(telemetry+15) == pos);
            observed = true;
        }
    }
    unsigned elapsed = now_us-issued;
    assert(elapsed >= HOLD_US && elapsed < HOLD_US+500);
    if (see_motor) assert(observed);
    check_stopped(pos);
    return elapsed;
}

int main(int argc, char **argv) {
    assert(argc == 3);
    const char *test = argv[1];
    const int dir = !strcmp(argv[2], "+1") ? 1 : -1;
    assert(dir == 1 || !strcmp(argv[2], "-1"));
    setup();
    bool dtr = !strncmp(test, "dtr-", 4);
    bool before_dispatch = CASE("usb-before-dispatch") || CASE("dtr-before-dispatch");
    bool before_ack = CASE("usb-before-ack") || CASE("dtr-before-ack");
    bool after_ack = CASE("usb-after-ack") || CASE("dtr-after-ack");
    bool cut = before_dispatch || before_ack || after_ack;
    bool returning = CASE("round-trip") || CASE("busy-reverse");
    bool stalled = CASE("tx-stall");
    assert(cut || returning || stalled || CASE("stop"));
    unsigned hold_a = 0, hold_b = 0;
    block_tx = stalled;
    queue_step(dir);
    uint8_t first_seq = seq;
    if (before_dispatch) {
        cut_link(dtr);
        assert(ack_seq != first_seq);
        check_stopped(0);
    } else {
        uint32_t start = now_us+10;
        poll_after(10); /* Command dispatched, phase advanced, ACK still queued. */
        assert(ack_seq != first_seq && stepper_running() && stepper_position() == dir);
        if (before_ack) {
            cut_link(dtr);
            assert(ack_seq != first_seq);
            check_stopped(dir);
        } else if (stalled) {
            hold_a = complete_hold(start, dir, false);
            advance(50000);
            assert(ack_seq != first_seq);
            block_tx = false;
            await_move_ack(ERR_OK);
        } else {
            await_move_ack(ERR_OK);
            assert(stepper_running() && stepper_position() == dir);
            if (after_ack || CASE("stop")) {
                advance(4000);
                assert(stepper_running());
                if (after_ack) cut_link(dtr);
                else command(CMD_STOP, NULL, 0, ERR_OK);
                assert(now_us-start < HOLD_US);
                check_stopped(dir);
            } else {
                if (CASE("busy-reverse")) {
                    queue_step(-dir);
                    await_move_ack(ERR_BUSY);
                    assert(stepper_running() && stepper_position() == dir);
                }
                hold_a = complete_hold(start, dir, true);
            }
        }
    }
    int first = before_dispatch ? 0 : dir;
    if (cut) {
        unsigned before = frame_count;
        advance(100000);
        assert(frame_count == before);
        check_stopped(first);
        if (!dtr) { proto_usb_link(true); poll_after(0); }
        stream_on(); /* Solicit fresh state after interruption. No reset or zero. */
    }
    confirm_idle(first);
    if (returning) {
        queue_step(-dir);
        uint32_t start = now_us+10;
        poll_after(10);
        assert(stepper_running() && stepper_position() == 0);
        await_move_ack(ERR_OK);
        hold_b = complete_hold(start, 0, true);
    }
    advance(100000);
    confirm_idle(returning ? 0 : first);
    printf("{\"case\":\"%s\",\"direction\":%d,\"initial_count\":0,"
           "\"outbound_count\":%d,\"first_ack_received\":%s,\"return_accepted\":%s,"
           "\"uninterrupted_holds_us\":[%u,%u],\"final_count\":%d,"
           "\"final_state\":%u,\"final_running\":false,\"dac_unchanged\":true}\n",
           test, dir, first, before_dispatch || before_ack ? "false" : "true",
           returning ? "true" : "false", hold_a, hold_b, stepper_position(), telemetry[19]);
    return 0;
}
