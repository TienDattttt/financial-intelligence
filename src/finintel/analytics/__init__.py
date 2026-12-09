"""Vectorized financial analytics.

Verified Sources:
    https://github.com/JerBouma/FinanceToolkit/blob/main/financetoolkit/ratios/profitability_model.py
    https://github.com/JerBouma/FinanceToolkit/blob/main/financetoolkit/models/dupont_model.py
    https://github.com/microsoft/qlib/blob/main/qlib/data/dataset/processor.py
"""

from __future__ import annotations

from finintel.analytics.tables import build_analytics_tables

__all__ = ["build_analytics_tables"]
