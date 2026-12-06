#ifndef TEST_IO_H
#define TEST_IO_H
#include <stdint.h>
uint32_t accel_test_read(unsigned word);
void accel_test_write(unsigned word, uint32_t value);
#define IORD(base, word) accel_test_read(word)
#define IOWR(base, word, value) accel_test_write(word, value)
#endif
