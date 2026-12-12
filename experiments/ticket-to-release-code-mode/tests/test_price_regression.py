"""Billing regression for the published Sonnet 5.5 cached-input rate."""
from decimal import Decimal
import unittest
from credential_smoke import CATALOG, price


class PriceRegression(unittest.TestCase):
    def test_claude_cached_reads_use_five_percent_of_base_input(self):
        # Published Sonnet 5.5 prices checked on December 11, 2026:
        # https://platform.claude.com/docs/en/models/sonnet-5-5/overview
        # This exercises the price calculation, not live cache support.
        actual=price(CATALOG['claude'],{'input':1000,'cached':1000,'output':0})
        self.assertEqual(actual,Decimal('0.0001'))


if __name__=='__main__':unittest.main()
