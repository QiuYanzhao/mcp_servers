"""最新流通市值字段的离线单元测试

不访问行情服务器：用假 client 提供 bars / finance_batch，验证股本解析、
市值计算、指数过滤、失败降级、缓存与批量透传。
"""

from types import SimpleNamespace

import pandas as pd
import pytest

from mcp_servers.stock_market import trading_calendar
from mcp_servers.stock_market.data_fetcher import StockDataFetcher

LATEST_DAY = "2026-11-30"


def _record(code="600519", shares=1_250_081_562.5, updated="2026-10-31"):
    return SimpleNamespace(
        code=code,
        circulating_shares=shares,
        updated_date=updated,
        full_code=f"sh{code}",
    )


class FakeFinanceClient:
    """假行情客户端：只实现 bars 与 finance_batch 两个入口"""

    def __init__(self, records=None, daily_df=None, raises=None):
        self._records = records if records is not None else []
        self._daily_df = daily_df
        self._raises = raises
        self.finance_calls = []

    def bars(self, symbol="", frequency=9, start=0, offset=100, **kwargs):
        if self._daily_df is None:
            return pd.DataFrame()
        return self._daily_df

    def finance_batch(self, codes):
        self.finance_calls.append(list(codes) if not isinstance(codes, str) else codes)
        if self._raises is not None:
            raise self._raises
        wanted = [codes] if isinstance(codes, str) else list(codes)
        picked = [r for r in self._records if r.code in {str(c)[-6:] for c in wanted}]
        return SimpleNamespace(records=tuple(picked))


def _daily_df(close=1465.5, day=LATEST_DAY):
    return pd.DataFrame(
        [
            {
                "datetime": f"{day} 15:00:00+08:00",
                "open": 1465.0,
                "high": 1490.0,
                "low": 1456.36,
                "close": close,
                "vol": 47754,
                "amount": 7007969792.0,
                "last_close": 1472.36,
                "shares": 4775406,
            }
        ]
    )


@pytest.fixture()
def fetcher(monkeypatch):
    """构造不依赖服务器的 StockDataFetcher"""
    f = StockDataFetcher.__new__(StockDataFetcher)
    f._server = "127.0.0.1:7709"
    f._use_server_manager = False
    f._client = None
    f._current_server = None
    f._stock_name_to_code = {}
    f._daily_cache = {}
    f._float_shares_cache = {}
    monkeypatch.setattr(
        trading_calendar,
        "latest_trading_day",
        lambda today=None: trading_calendar.parse_date(LATEST_DAY),
    )
    return f


class TestFloatSharesLookup:
    def test_returns_shares_and_as_of(self, fetcher):
        fetcher._client = FakeFinanceClient(records=[_record()])

        shares = fetcher._get_float_shares("600519")

        assert shares == (1250081562, "2026-10-31")

    def test_zero_shares_returns_none(self, fetcher):
        """退市/无数据代码返回 0 股本，应按取不到处理"""
        fetcher._client = FakeFinanceClient(records=[_record(shares=0.0)])

        assert fetcher._get_float_shares("600519") is None

    def test_index_aggregate_shares_filtered(self, fetcher):
        """指数代码返回成分股加总的万亿级股本，必须过滤"""
        fetcher._client = FakeFinanceClient(records=[_record(code="399001", shares=2.47e12)])

        assert fetcher._get_float_shares("399001") is None

    def test_code_mismatch_returns_none(self, fetcher):
        """主站对无效代码会回 sz+\\x00 占位，代码不一致视为无数据"""
        fetcher._client = FakeFinanceClient(records=[SimpleNamespace(
            code="\x00\x00\x00\x00\x00\x00",
            circulating_shares=1_000.0,
            updated_date="2026-10-31",
            full_code="sz\x00\x00\x00\x00\x00\x00",
        )])

        assert fetcher._get_float_shares("600519") is None

    def test_exception_degrades_to_none(self, fetcher):
        fetcher._client = FakeFinanceClient(raises=RuntimeError("7709 timeout"))

        assert fetcher._get_float_shares("600519") is None

    def test_cached_within_same_day(self, fetcher):
        client = FakeFinanceClient(records=[_record()])
        fetcher._client = client

        assert fetcher._get_float_shares("600519") is not None
        assert fetcher._get_float_shares("600519") is not None
        assert len(client.finance_calls) == 1

    def test_none_result_also_cached(self, fetcher):
        """取不到时也缓存，避免反复打主站"""
        client = FakeFinanceClient(records=[])
        fetcher._client = client

        assert fetcher._get_float_shares("600519") is None
        assert fetcher._get_float_shares("600519") is None
        assert len(client.finance_calls) == 1


class TestMarketCapFields:
    def test_computes_market_value_yi(self, fetcher):
        fields = fetcher._market_cap_fields((1_250_081_562, "2026-10-31"), 1465.5)

        assert fields["float_market_value_yi"] == 18319.95
        assert fields["float_shares_as_of"] == "2026-10-31"
        assert set(fields) == {"float_market_value_yi", "float_shares_as_of"}

    @pytest.mark.parametrize("shares,price", [(None, 10.0), ((1_000, "2026-10-31"), 0.0)])
    def test_missing_inputs_yield_all_null(self, fetcher, shares, price):
        fields = fetcher._market_cap_fields(shares, price)

        assert set(fields.values()) == {None}

    def test_historical_day_returns_null(self, fetcher):
        """历史日期不返回市值：历史价与当前股本混口径会失真"""
        fields = fetcher._market_cap_fields((1_250_081_562, "2026-10-31"), 1465.5, "2026-11-27")

        assert set(fields.values()) == {None}

    def test_latest_day_returns_value(self, fetcher):
        fields = fetcher._market_cap_fields((1_000_000_000, "2026-10-31"), 20.0, LATEST_DAY)

        assert fields["float_market_value_yi"] == 200.0


class TestBatchPrefetch:
    def test_single_request_covers_all_codes(self, fetcher):
        client = FakeFinanceClient(records=[_record(code="600519"), _record(code="000001", shares=1e10)])
        fetcher._client = client

        resolved = fetcher._prefetch_float_shares(["600519", "000001", "300750"])

        assert len(client.finance_calls) == 1
        assert resolved["600519"][0] == 1250081562
        assert resolved["000001"][0] == 10_000_000_000
        assert resolved["300750"] is None

    def test_reuses_cache(self, fetcher):
        client = FakeFinanceClient(records=[_record()])
        fetcher._client = client

        fetcher._prefetch_float_shares(["600519"])
        fetcher._prefetch_float_shares(["600519"])

        assert len(client.finance_calls) == 1


class TestPayloadIntegration:
    def test_daily_kline_carries_market_cap(self, fetcher):
        fetcher._client = FakeFinanceClient(records=[_record()], daily_df=_daily_df())

        result = fetcher.get_daily_kline("600519", count=1)

        assert result["float_market_value_yi"] == 18319.95
        assert result["float_shares_as_of"] == "2026-10-31"
        assert "float_shares" not in result
        assert "float_market_value" not in result
        assert result["indicators"]["market_cap"]

    def test_daily_kline_without_shares_still_returns_data(self, fetcher):
        fetcher._client = FakeFinanceClient(records=[], daily_df=_daily_df())

        result = fetcher.get_daily_kline("600519", count=1)

        assert result["float_market_value_yi"] is None
        assert len(result["data"]) == 1

    def test_minute_payload_does_not_query_finance_when_shares_passed(self, fetcher):
        """批量路径透传股本：payload 不应再自行请求财务接口"""
        client = FakeFinanceClient(records=[], daily_df=_daily_df(day=LATEST_DAY))
        fetcher._client = client

        fetcher._fetch_minute_payload(
            "600519", LATEST_DAY, None, "", (1_000_000_000, "2026-10-31")
        )

        assert client.finance_calls == []

    def test_market_cap_fields_helper_is_consistent(self, fetcher):
        """市值（亿元）= 股本 × 价格 / 1e8"""
        fields = fetcher._market_cap_fields((123_456_789, "2026-10-31"), 12.34)

        assert fields["float_market_value_yi"] == pytest.approx(
            123_456_789 * 12.34 / 1e8, abs=0.01
        )
