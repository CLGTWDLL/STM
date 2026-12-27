#pragma once
#include "proto_usb.h"

#ifdef PANDA_H1
#define XTALK_REQUEST "XP16"
#define XTALK_ADC_FLAGS 0x81u
#else
#define XTALK_REQUEST "XT16"
#define XTALK_ADC_FLAGS 0x19u
#endif

bool xtalk_pending(void);
void xtalk_cancel_tx(void);
proto_error_t xtalk_run(uint8_t ch, uint8_t seq);
void xtalk_tx_poll(void);
