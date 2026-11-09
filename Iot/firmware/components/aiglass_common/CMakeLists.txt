idf_component_register(SRCS "aiglass_common.c" "defl_fixed.c"
                       INCLUDE_DIRS "include"
                       REQUIRES esp_driver_usb_serial_jtag esp_timer mbedtls nvs_flash)
