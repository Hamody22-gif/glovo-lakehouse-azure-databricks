"""Shared cleaning functions for the Silver layer."""

from pyspark.sql import Column
from pyspark.sql import functions as F

POLISH = "ąćęłńóśźżĄĆĘŁŃÓŚŹŻ"
ASCII = "acelnoszzACELNOSZZ"


def city_key(column: Column) -> Column:
    """Simplify a city name for matching: no Polish accents, no outer spaces, lowercase.

    Example: " ŁÓDŹ ", "Lodz" and "Łódź" all become "lodz".
    """
    return F.lower(F.trim(F.translate(column, POLISH, ASCII)))




def clean_price(column: Column) -> Column:
    """Turn a messy price text into a decimal number with 2 decimals.

    Example: "12,50", " 8.53 zl " and "51.760000000000005" become 12.50, 8.53 and 51.76.
    Returns NULL if the text is still not a number.
    """
    text = F.lower(F.trim(column))
    text = F.regexp_replace(text, "zł|zl", "")
    text = F.regexp_replace(text, ",", ".")
    return F.trim(text).try_cast("decimal(10,2)")
