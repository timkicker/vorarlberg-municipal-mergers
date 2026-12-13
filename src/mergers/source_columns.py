"""Column names of the Statistics Austria open data files, kept as in the source and given English names here."""

# gemhh_at_2000_2019.csv, basic municipal budget data
COL_INHABITANTS = "F-EINWOHNER"  # inhabitants
COL_ORDINARY_SPENDING = "F-SUMME_1"  # ordinary budget, spending
COL_ORDINARY_REVENUE = "F-SUMME_2"  # ordinary budget, revenue
COL_EXTRAORDINARY_SPENDING = "F-SUMME_5"  # extraordinary budget, spending
COL_EXTRAORDINARY_REVENUE = "F-SUMME_6"  # extraordinary budget, revenue
COL_OWN_REVENUE = "F-SEIN_SUMME"  # own revenue, total
COL_FEES = "F-SEIN_GEBUEHREN"  # own revenue, fees
COL_TAX_SHARES = "F-SEIN_ERTRAG"  # shares of federal taxes
COL_DEBT = "F-SCHU_SUMME"  # total debt

# gemua_at_*.csv, municipal finances by sub-section
COL_SPENDING = "F-LJ_1"  # spending of the year
COL_REVENUE = "F-LJ_2"  # revenue of the year

# tour_ua_land*.csv, tourism
COL_OVERNIGHT_STAYS = "F-UEB"  # overnight stays

# vpi15.csv, consumer price index 2015
COL_CPI = "F-VPIMZBM"  # index value

# bevstand_*.csv and other STATcube exports, population
COL_POPULATION_JAN1 = "F-ISIS-1"  # population at 1 January

# classification columns of the Statistics Austria open data and STATcube exports
COL_MUNICIPALITY_CODE = "C-C41-2"  # municipality code (gemua, gemhh), values like "60101"
COL_STATAT_YEAR = "C-A10-0"  # year, values like "A10-2019"
COL_SUBSECTION = "C-VAUAB-0"  # budget sub-section (Unterabschnitt), values like "VAUAB-000"
COL_MUNICIPALITY_CURRENT = "C-GRGEMAKT-0"  # municipality in current boundaries, values like "GRGEMAKT-80101"
COL_AGE_GROUP = "C-GALTEJ112-0"  # age in single years (bevstand)
COL_CPI_PERIOD = "C-VPIZR-0"  # period of the consumer price index, values like "VPIZR-2014"
COL_CPI_SERIES = "C-VPI5-0"  # series of the consumer price index, "VPI-0" is the overall index
COL_TOURISM_REGION = "C-W96-0"  # tourism region or state in the overnight stays table
COL_TOURISM_MONTH = "C-SDB_TIT-0"  # month as YYYYMM in the overnight stays table
