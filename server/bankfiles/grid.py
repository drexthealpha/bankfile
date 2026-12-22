"""What a CSV file and an .xlsx sheet have in common: rows of cells, and where a writer may add cells to them."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

MAX_ROWS = 100_000  # blank ones included
MAX_COLUMNS = 300


@dataclass(frozen=True)
class Question:
    about: str  # the Mapping field, or the column field, that is still open
    text: str
    choices: tuple = ()


@dataclass
class Cell:
    text: str = ""  # as the person sees it
    number: Decimal | None = None  # when the sheet stores a real number
    day: date | None = None  # when the sheet stores a real date
    damage: str = ""  # why this cell cannot be trusted
    formula: bool = False
    symbols: str = ""  # currency text that the number format adds


@dataclass
class Row:
    number: int  # as shown by a spreadsheet program
    cells: list
    hidden: bool = False
    end: int = 0  # where the writer adds cells: characters in a CSV, bytes in a sheet
    start: int = 0


@dataclass
class Grid:
    version: str
    rows: list
    sheet: str = ""
    hidden: bool = False
    hidden_columns: set = field(default_factory=set)
    encoding: str = ""
    delimiter: str = ""
    part: str = ""  # name of the sheet's file inside the .xlsx
    text: str = ""  # decoded CSV


EMPTY = Cell()


def letter(position: int) -> str:
    """0 -> A, 26 -> AA."""
    name, position = "", position + 1
    while position:
        position, rest = divmod(position - 1, 26)
        name = chr(65 + rest) + name
    return name
