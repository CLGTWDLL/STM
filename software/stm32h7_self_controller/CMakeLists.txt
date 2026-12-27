cmake_minimum_required(VERSION 3.20)
set(ROOT "${CMAKE_CURRENT_SOURCE_DIR}")
set(CMAKE_TOOLCHAIN_FILE "${CMAKE_CURRENT_LIST_DIR}/cmake/gcc-arm-none-eabi.cmake")
project(stm32h7_self_controller C ASM)
set(T ${PROJECT_NAME}.elf)
set(USB Middlewares/ST/STM32_USB_Device_Library)
set(HAL Drivers/STM32H7xx_HAL_Driver)
set(SOURCES startup_stm32h723xx.s
    Core/Src/main.c Core/Src/stm32h7xx_it.c Core/Src/system_stm32h7xx.c
    Core/Src/dwt_delay.c Core/Src/drv_ads8685.c Core/Src/drv_adc.c Core/Src/drv_ad5761.c
    Core/Src/crosstalk.c Core/Src/pa4_saw.c Core/Src/drv_stepper.c Core/Src/proto_usb.c Core/Src/stm_engine.c
    USB_DEVICE/App/usb_device.c USB_DEVICE/App/usbd_cdc_if.c USB_DEVICE/App/usbd_desc.c
    USB_DEVICE/Target/usbd_conf.c
    ${USB}/Core/Src/usbd_core.c ${USB}/Core/Src/usbd_ctlreq.c ${USB}/Core/Src/usbd_ioreq.c
    ${USB}/Class/CDC/Src/usbd_cdc.c)
foreach(driver hal hal_cortex hal_gpio hal_pcd hal_pcd_ex hal_pwr hal_pwr_ex hal_rcc hal_rcc_ex ll_usb)
    list(APPEND SOURCES ${HAL}/Src/stm32h7xx_${driver}.c)
endforeach()
set(INCS Core/Inc Core/Src USB_DEVICE/App USB_DEVICE/Target ${USB}/Core/Inc ${USB}/Class/CDC/Inc
    ${HAL}/Inc ${HAL}/Inc/Legacy Drivers/CMSIS/Device/ST/STM32H7xx/Include Drivers/CMSIS/Include)
list(TRANSFORM INCS PREPEND "${ROOT}/")
list(TRANSFORM SOURCES PREPEND "${ROOT}/")
add_executable(${T} ${SOURCES})
set_property(TARGET ${T} APPEND PROPERTY LINK_DEPENDS "${ROOT}/STM32H723ZGTX_FLASH.ld")
target_include_directories(${T} PRIVATE ${INCS})
target_compile_definitions(${T} PRIVATE STM32H723xx USE_HAL_DRIVER)
option(STM_LAB "Build H2 v1.8 with relaxed approach and PID checks" OFF)
if(STM_LAB)
    target_compile_definitions(${T} PRIVATE STM_LAB=1)
endif()
set(CPU -mcpu=cortex-m7 -mthumb -mfpu=fpv5-d16 -mfloat-abi=hard)
target_compile_options(${T} PRIVATE ${CPU} -Wall -fdata-sections -ffunction-sections -O2 -g3
    "$<$<COMPILE_LANGUAGE:ASM>:-x;assembler-with-cpp>")
target_link_options(${T} PRIVATE ${CPU} -T${ROOT}/STM32H723ZGTX_FLASH.ld --specs=nano.specs --specs=nosys.specs
    -nostartfiles -Wl,-Map=${PROJECT_NAME}.map,--cref -Wl,--gc-sections,--print-memory-usage)
target_link_libraries(${T} PRIVATE m)
add_custom_command(TARGET ${T} POST_BUILD
    BYPRODUCTS ${PROJECT_NAME}.bin ${PROJECT_NAME}.hex
    COMMAND ${CMAKE_OBJCOPY} -O binary -S ${T} ${PROJECT_NAME}.bin
    COMMAND ${CMAKE_OBJCOPY} -O ihex ${T} ${PROJECT_NAME}.hex
    COMMAND ${CMAKE_SIZE} ${T} VERBATIM)
