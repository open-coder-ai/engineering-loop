# A 32-bit x86 program for tests/test_verify_box.py: it prints a line, then makes three sockets and exits with a bit
# for each that was made: 1 socket(AF_INET) through socket(), 2 socket(AF_INET) through socketcall(), 4
# socket(AF_UNIX) through socket(). Build: as --32 sock32.s -o sock32.o && ld -m elf_i386 sock32.o -o sock32
        .section .data
message: .ascii "hello32\n"
arguments: .long 2, 2, 0
pair: .long 0, 0
pairarguments: .long 1, 1, 0, pair
        .section .text
        .globl _start
_start:
        movl $4, %eax
        movl $1, %ebx
        movl $message, %ecx
        movl $8, %edx
        int $0x80
        xorl %esi, %esi
        movl $359, %eax
        movl $2, %ebx
        movl $2, %ecx
        xorl %edx, %edx
        int $0x80
        testl %eax, %eax
        js 1f
        orl $1, %esi
1:      movl $102, %eax
        movl $1, %ebx
        movl $arguments, %ecx
        int $0x80
        testl %eax, %eax
        js 2f
        orl $2, %esi
2:      movl $359, %eax
        movl $1, %ebx
        movl $1, %ecx
        xorl %edx, %edx
        int $0x80
        testl %eax, %eax
        js 3f
        orl $4, %esi
3:      movl $102, %eax
        movl $8, %ebx
        movl $pairarguments, %ecx
        int $0x80
        testl %eax, %eax
        js 4f
        orl $8, %esi
4:      movl $1, %eax
        movl %esi, %ebx
        int $0x80
