"""Explicit aliases confirmed for this app; never guess an unknown symbol."""
ALIASES = {'FVRO': 'FRVO', 'TSMC': 'TSM', 'ASMI': 'ASMIY'}
KNOWN_NAMES = {'ASMIY': 'ASM International N.V.'}


def normalize_symbol(symbol):
    value = symbol.strip().upper()
    return ALIASES.get(value, value)
