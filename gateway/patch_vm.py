"""Bounded interpreter for the arithmetic patches in the supported build.

No JavaScript execution, DOM, eval or native calls. The sparse mask depends only
on 16 bits of the loader checksum. Enumerating that finite state and validating
the patched program and the entire decoded table avoids generating JS source.
"""
from dataclasses import dataclass
from functools import lru_cache

from .codec import decode_challenge_table, decode_custom_base64
from .constants import ALPHABET, BRANCH_LIMIT, COUNTER_START, INITIAL_CHAR, TABLE_SIZE


@dataclass(frozen=True)
class ProgramPatch:
    function_index: int
    metadata: int
    bytecode: bytes


def decode_sparse_program_mask(data: bytes, *, seed: int) -> bytes:
    """Undo the supported runtime's sparse XOR mask."""
    words = []
    for _ in range(4):
        seed = 15679 * (seed & 0xFFFF) + 2531011
        words.append(seed)
    key = b''.join(word.to_bytes(4, 'big') for word in words)
    result = bytearray(data)
    for start in range(20, len(result), 16):
        remaining = min(len(result) - start, 16)
        index = start % remaining
        result[start + index] ^= key[index]
    return bytes(result)


class PatchError(ValueError):
    pass


def parse_patches(prefix: bytes) -> tuple[ProgramPatch, ...]:
    if len(prefix) < 2 or not 1 <= prefix[1] <= 13:
        raise PatchError('Expected one to thirteen arithmetic patches')
    offset, result = 2, []
    for _ in range(prefix[1]):
        if offset + 3 > len(prefix):
            raise PatchError('Truncated patch header')
        index, metadata, size = prefix[offset:offset + 3]
        offset += 3
        if offset + size > len(prefix):
            raise PatchError('Truncated patch body')
        result.append(ProgramPatch(index, metadata, prefix[offset:offset + size]))
        offset += size
    indices = [p.function_index for p in result]
    allowed = [32, *range(20, 32)]
    if offset != len(prefix) or indices != [i for i in allowed if i in indices]:
        raise PatchError('Unexpected patch layout')
    return tuple(result)


@lru_cache(maxsize=4096)
def validate_code(code: bytes) -> None:
    """Check instruction boundaries, restricted references and branch targets."""
    pc, boundaries, jumps = 0, set(), []
    while pc < len(code):
        boundaries.add(pc)
        op, pc = code[pc], pc + 1
        if op in (12, 45, 47, 88, 94, 99, 100, 20, 13, 16, 19, 55, 28, 112, 11):
            continue
        if op in (56, 58, 44, 62, 10, 7):
            if pc >= len(code):
                raise PatchError('Missing instruction operand')
            value, pc = code[pc], pc + 1
            if op == 56 and value != 0 or op == 44 and value >= 16:
                raise PatchError('Unsupported argument/local index')
            if op in (62, 10, 7):
                jumps.append(pc - value if op == 7 else pc + value)
            continue
        if op == 38:
            if pc >= len(code):
                raise PatchError('Truncated assignment')
            ref, pc = code[pc], pc + 1
            if ref == 22:
                continue
            if ref != 39 or pc >= len(code) or code[pc] >= 16:
                raise PatchError('Unsupported assignment reference')
            pc += 1
            continue
        if op in (48, 46):
            if pc + 2 > len(code) or code[pc] != 9 or not 20 <= code[pc + 1] <= 33:
                raise PatchError('Unsupported function reference')
            pc += 2
            continue
        raise PatchError('Unsupported arithmetic patch opcode')
    if not code or code[-1] != 12 or any(target not in boundaries for target in jumps):
        raise PatchError('Invalid patch control flow')


class ArithmeticVM:
    def __init__(self, patches: tuple[ProgramPatch, ...]):
        self.code = {p.function_index: p.bytecode for p in patches}
        for code in self.code.values():
            validate_code(code)
        self.budget = 1000

    def call(self, index: int, array: list[int], depth: int = 0) -> int:
        if depth > 8 or len(array) != 8:
            raise PatchError('Patch recursion or array limit exceeded')
        code, pc, stack, locals_ = self.code[index], 0, [], [0] * 16
        while pc < len(code):
            self.budget -= 1
            if self.budget < 0:
                raise PatchError('Patch instruction budget exceeded')
            op, pc = code[pc], pc + 1
            if op == 56:
                pc += 1
                stack.append(array)
            elif op == 58:
                stack.append(code[pc]); pc += 1
            elif op == 44:
                stack.append(locals_[code[pc]]); pc += 1
            elif op == 38:
                value = stack.pop()
                ref, pc = code[pc], pc + 1
                if ref == 39:
                    locals_[code[pc]] = value; pc += 1
                else:
                    position, base = stack.pop(), stack.pop()
                    if base is not array or not isinstance(position, int) or not 0 <= position < 8:
                        raise PatchError('Out-of-range patch array assignment')
                    array[position] = value
            elif op in (48, 46):
                argument = stack.pop(); target = code[pc + 1]; pc += 2
                if target == 33 and isinstance(argument, int):
                    result = argument % 8
                elif argument is array:
                    result = self.call(target, argument, depth + 1)
                else:
                    raise PatchError('Unsupported patch function argument')
                if op == 48:
                    stack.append(result)
            elif op in (62, 10, 7):
                jump, pc = code[pc], pc + 1
                if op != 62 or not stack.pop():
                    pc += -jump if op == 7 else jump
            elif op == 11:
                position, base = stack.pop(), stack.pop()
                if base is not array or not isinstance(position, int) or not 0 <= position < 8:
                    raise PatchError('Out-of-range patch array read')
                stack.append(array[position])
            elif op in (28, 112):
                value = stack.pop()
                stack.append(int(not value) if op == 28 else -value)
            elif op == 12:
                if not stack or not isinstance(stack[-1], int):
                    raise PatchError('Invalid patch return stack')
                return stack[-1]
            else:
                right, left = stack.pop(), stack.pop()
                if not isinstance(left, int) or not isinstance(right, int):
                    raise PatchError('Non-numeric patch arithmetic')
                if op == 45: value = left + right
                elif op == 47: value = left - right
                elif op == 88: value = left * right
                elif op == 94: value = left % right
                elif op == 99: value = left ^ right
                elif op == 100: value = left | right
                elif op == 20: value = left & right
                elif op == 13: value = int(left > right)
                elif op == 16: value = int(left < right)
                elif op == 19: value = int(left == right)
                elif op == 55: value = int(left != right)
                else: raise PatchError('Unsupported patch operation')
                if abs(value) > 2**53:
                    raise PatchError('Arithmetic outside the supported JS integer range')
                stack.append(value)
        raise PatchError('Patch did not return')

    def table_key(self) -> bytes:
        counter = COUNTER_START
        product0 = INITIAL_CHAR
        total, product = counter + product0, (counter + product0) * counter
        array = list(range(8))
        self.call(32, array)
        array[0] = counter + self.call(20, array)
        if array[0] > BRANCH_LIMIT:
            array[1] = total + self.call(21, array)
            multiplier = array[1]
            array[0] = multiplier * self.call(22, array)
        else:
            array[1] = product + self.call(22, array)
        return bytes(min(abs(v), 255) for v in array)


def recover_challenge(cd: str) -> tuple[bytes, ...]:
    """Recover the unique full table from the finite loader mask state space."""
    alphabet = ALPHABET
    raw = decode_custom_base64(cd, alphabet)
    if len(raw) < 2:
        raise ValueError('Truncated challenge')
    end = 2 + int.from_bytes(raw[:2], 'big')
    if end >= len(raw) or end > 4096:
        raise ValueError('Invalid arithmetic patch section length')
    encrypted = raw[2:end]
    seen, matches = set(), set()
    for low16 in range(65536):
        prefix = decode_sparse_program_mask(encrypted, seed=low16)
        if prefix in seen:
            continue
        seen.add(prefix)
        try:
            patches = parse_patches(prefix)
            vm = ArithmeticVM(patches)
            key = vm.table_key()
            table = decode_challenge_table(cd, alphabet=alphabet, xor_key=key)
            if len(table) != TABLE_SIZE or len(table[2]) != 48:
                continue
            if len(table[16]) != 16 or len(table[17]) != 16:
                continue
            if not table[21].isdigit() or not table[47].isdigit():
                continue
            if not 0 < int(table[21]) < 2**32 or not 0 <= int(table[47]) < 2**32:
                continue
            matches.add(table)
        except (ValueError, IndexError, KeyError, TypeError, ArithmeticError):
            continue
    if len(matches) != 1:
        raise ValueError(f'Expected one validated challenge table, found {len(matches)}')
    return next(iter(matches))
