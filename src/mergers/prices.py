"""Consumer price index of Statistics Austria, annual averages, and factors into prices of 2024.

Reads data/raw/vpi15.csv and data/raw/vpi10.csv.
"""

import csv

from mergers import paths
from mergers.source_columns import COL_CPI, COL_CPI_PERIOD, COL_CPI_SERIES

CPI_SERIES = "VPI-0"  # the overall index in the files of Statistics Austria
PRICE_YEAR = 2024  # euros are put into prices of this year
LINK_YEAR = 2015  # base year of the index 2015, where the index 2010 is linked to it
BASE_VALUE = 100.0  # value of an index in its base year
OLDER_BASE_YEAR = 2010  # base year of the index 2010


def annual_index(file_name: str) -> dict:
    """Year -> annual average of the overall consumer price index in one file of Statistics Austria."""
    index = {}
    with open(paths.RAW / file_name, encoding="utf-8") as handle:
        for row in csv.DictReader(handle, delimiter=";"):
            period = row[COL_CPI_PERIOD].removeprefix("VPIZR-")
            # four digits mark an annual average, months carry more
            if row[COL_CPI_SERIES] == CPI_SERIES and len(period) == 4:
                index[int(period)] = float(row[COL_CPI].replace(",", "."))
    return index


def cpi() -> dict:
    """Year -> annual average of the consumer price index, 2015 = 100.

    Each file starts the year after its base year, which is 100 by definition. Years before 2015
    come from the index 2010, linked through the base year 2015.
    """
    index = annual_index("vpi15.csv")
    older = annual_index("vpi10.csv")
    older.setdefault(OLDER_BASE_YEAR, BASE_VALUE)
    link = BASE_VALUE / older[LINK_YEAR]
    for year, value in older.items():
        index.setdefault(year, value * link)
    return index



def to_price_year(years) -> dict:
    """Year -> factor that puts euros of that year into prices of PRICE_YEAR."""
    index = cpi()
    return {year: index[PRICE_YEAR] / index[year] for year in years}
