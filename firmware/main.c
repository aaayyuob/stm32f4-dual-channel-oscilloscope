#include "stm32f4xx.h"

// Sends a single byte over external USB-to-TTL (USART2 - PD5 TX)
static void uart_send_byte(uint8_t c) {
    while (!(USART2->SR & USART_SR_TXE));
    USART2->DR = c;
}

// Converts a 16-bit unsigned integer into ASCII decimal characters and transmits via UART
static void uart_send_uint(uint16_t val) {
    char buf[5];
    int8_t i = 0;
    if (val == 0) {
        uart_send_byte('0');
        return;
    }
    while (val > 0) {
        buf[i++] = (char)('0' + (val % 10));
        val /= 10;
    }
    while (i > 0) {
        uart_send_byte((uint8_t)buf[--i]);
    }
}

int main(void) {
    uint16_t ch1_val = 0, ch2_val = 0;

    // 1. Enable peripheral clocks (16 MHz HSI): GPIOA, GPIOC, GPIOD, TIM6, USART2, ADC1, ADC2
    RCC->AHB1ENR |= RCC_AHB1ENR_GPIOAEN | RCC_AHB1ENR_GPIOCEN | RCC_AHB1ENR_GPIODEN;
    RCC->APB1ENR |= RCC_APB1ENR_TIM6EN  | RCC_APB1ENR_USART2EN;
    RCC->APB2ENR |= RCC_APB2ENR_ADC1EN  | RCC_APB2ENR_ADC2EN;

    // 2. Configure GPIO pins (conflict-free pinout on STM32F429I-DISC1):
    //    PA5 -> ADC1_IN5  (CH1 Analog Input, 0V - 3.3V)
    //    PC3 -> ADC2_IN13 (CH2 Analog Input, 0V - 3.3V parallel split)
    //    PD5 -> USART2_TX (External USB-to-TTL RXD, AF7, 5V-tolerant)
    GPIOA->MODER  |= GPIO_MODER_MODER5;      // PA5 -> Analog mode
    GPIOC->MODER  |= GPIO_MODER_MODER3;      // PC3 -> Analog mode

    GPIOD->MODER  |= GPIO_MODER_MODER5_1;    // PD5 -> Alternate Function mode
    GPIOD->AFR[0] |= (7U << 20);             // PD5 -> AF7 (USART2_TX)

    // 3. Configure USART2 (PD5 TX) for 115200 bps @ 16 MHz (BRR = 0x8B)
    USART2->BRR  = 0x8B;
    USART2->CR1 |= USART_CR1_TE | USART_CR1_UE;

    // 4. Configure ADC1 (PA5 - Channel 5) and ADC2 (PC3 - Channel 13) with 84-cycle sampling time
    ADC1->SMPR2 |= ADC_SMPR2_SMP5_2;
    ADC1->SQR3   = ADC_SQR3_SQ1_2 | ADC_SQR3_SQ1_0;
    ADC1->CR2   |= ADC_CR2_ADON;

    ADC2->SMPR1 |= ADC_SMPR1_SMP13_2;
    ADC2->SQR3   = ADC_SQR3_SQ1_3 | ADC_SQR3_SQ1_2 | ADC_SQR3_SQ1_0;
    ADC2->CR2   |= ADC_CR2_ADON;

    // 5. Configure TIM6 for exact 1000 Hz (1 ms) tick: 16 MHz / ((15 + 1) * (999 + 1)) = 1000 Hz
    TIM6->PSC  = 15;
    TIM6->ARR  = 999;
    TIM6->EGR  = TIM_EGR_UG;
    TIM6->SR   = 0;
    TIM6->CR1 |= TIM_CR1_CEN;

    while (1) {
        if (TIM6->SR & TIM_SR_UIF) {
            TIM6->SR &= ~TIM_SR_UIF;

            // Trigger simultaneous dual-ADC conversions to eliminate inter-channel phase shift
            ADC1->CR2 |= ADC_CR2_SWSTART;
            ADC2->CR2 |= ADC_CR2_SWSTART;

            while (!(ADC1->SR & ADC_SR_EOC));
            while (!(ADC2->SR & ADC_SR_EOC));
            ch1_val = (uint16_t)ADC1->DR;
            ch2_val = (uint16_t)ADC2->DR;

            // Transmit comma-separated 12-bit sample frame: "ch1,ch2\n"
            uart_send_uint(ch1_val);
            uart_send_byte(',');
            uart_send_uint(ch2_val);
            uart_send_byte('\n');
        }
    }
}