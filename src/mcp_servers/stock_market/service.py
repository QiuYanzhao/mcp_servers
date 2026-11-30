"""
A股行情数据MCP服务

提供A股市场数据获取功能，包括：
- 1分钟K线数据（单日K线形状、量能，服务器端前复权）
- 日K数据（含5/10/20日均线、涨跌停、昨收、成交量股/手）
- 分时走势（价格 + 服务器均价线 + 每分钟成交量）
- 最新流通市值（最新价 × 最新流通股本，返回亿元）
- 服务器自动探测和故障转移
"""

import json
import logging
import threading

from ..base import BaseMCPServer
from .data_fetcher import StockDataFetcher
from .server_manager import get_server_manager

# 配置日志
logger = logging.getLogger(__name__)


class StockMarketService(BaseMCPServer):
    """
    A股行情数据MCP服务

    提供A股市场数据获取功能，基于eltdx（通达信数据接口）实现。
    支持服务器自动探测和故障转移。
    """

    def __init__(self):
        """初始化A股行情数据服务"""
        super().__init__("stock-market-service", "1.0.0")

        # 获取服务器管理器（仅创建实例，不阻塞缓存解析/首次探测）
        logger.info("正在初始化服务器管理器...")
        self._server_manager = get_server_manager()

        # 初始化数据获取器（使用服务器管理器模式）
        self._data_fetcher = StockDataFetcher(use_server_manager=True)
        self.register_tools()
        self.register_resources()
        logger.info("A股行情数据服务初始化完成")

        # 后台读取缓存；只有缓存为空时才会执行首次并发探测。
        resolve_thread = threading.Thread(target=self._resolve_servers, daemon=True)
        resolve_thread.start()

    def __del__(self):
        """析构函数，关闭连接"""
        if hasattr(self, "_data_fetcher"):
            self._data_fetcher.close()

    def _resolve_servers(self):
        """后台解析服务器缓存，缓存为空时执行首次探测。"""
        try:
            if self._server_manager.start():
                logger.info(
                    "服务器解析完成，来源: %s，可用服务器: %d 台",
                    self._server_manager.get_server_source(),
                    self._server_manager.get_server_count(),
                )
            else:
                logger.warning("服务器解析未找到可用服务器")
        except Exception as e:
            logger.error("服务器解析异常: %s", e)

    def register_tools(self):
        """注册工具方法"""

        @self._tool(structured_output=False)
        def get_minute_kline(stock_code: str = "", stock_name: str = "", date: str = "", adaptive_threshold: float = 1.0) -> str:
            """
            获取单只股票指定交易日的1分钟K线（分时形状与量能，前复权）。
            date 格式 YYYY-MM-DD，留空=最近交易日；adaptive_threshold 默认1.0即抽点（只保留关键转折点），传0保留全量点。
            顶层含 float_market_value_yi(当日流通市值,亿元)、float_shares_as_of(股本快照日)；
            流通市值按当日最后一根收盘价 × 最新流通股本计算，查询历史日期时为空（股本为当前快照口径）。
            """
            try:
                symbol = self._data_fetcher.resolve_stock_code(stock_code, stock_name)
                logger.info(f"获取1分钟K线数据: {symbol}, 日期: {date or '最近交易日'}, 阈值: {adaptive_threshold}")
                result = self._data_fetcher.get_minute_data(symbol, date, adaptive_threshold, stock_name)
                return json.dumps(result, ensure_ascii=False)
            except Exception as e:
                logger.error(f"获取1分钟K线数据失败: {e}")
                return json.dumps({"error": str(e)}, ensure_ascii=False)

        @self._tool(structured_output=False)
        def get_minute_kline_batch(stocks: list | None = None, date: str = "", adaptive_threshold: float = 1.0) -> str:
            """
            批量获取多只股票同一交易日的1分钟K线（5线程并发，单只失败不影响其余）。
            stocks 每项 {“code”：“600602”,“name”：“云赛智联”}，单次最多30只；date 留空=最近交易日。
            results 每项含 float_market_value_yi(亿元)、float_shares_as_of(股本快照日)（同 1分钟K线口径）。
            """
            try:
                if not stocks:
                    return json.dumps(
                        {
                            "date": "",
                            "results": [],
                            "errors": [{"code": "", "name": "", "reason": "stocks 参数为空"}],
                            "meta": {"total": 0, "success": 0, "failed": 1, "workers": 0, "nodes": []},
                        },
                        ensure_ascii=False,
                    )
                # 单次最多 30 只，防止超时/超长响应
                stocks = stocks[:30]
                logger.info(
                    "批量获取1分钟K线数据: %d 只, 日期: %s, 阈值: %s",
                    len(stocks),
                    date or "最近交易日",
                    adaptive_threshold,
                )
                result = self._data_fetcher.get_minute_data_batch(
                    stocks, date, adaptive_threshold, max_workers=5
                )
                return json.dumps(result, ensure_ascii=False)
            except Exception as e:
                logger.error(f"批量获取1分钟K线数据失败: {e}")
                return json.dumps(
                    {
                        "date": "",
                        "results": [],
                        "errors": [{"code": "", "name": "", "reason": str(e)}],
                        "meta": {"total": 0, "success": 0, "failed": 1, "workers": 0, "nodes": []},
                    },
                    ensure_ascii=False,
                )

        @self._tool(structured_output=False)
        def get_daily_kline(stock_code: str = "", stock_name: str = "", count: int = 120) -> str:
            """
            获取股票日K线（前复权，含 ma5/ma10/ma20、涨跌停价与是否涨跌停）。
            返回字段：datetime/open/high/low/close/volume(手)/shares(股)/amount/ma5/ma10/ma20/pre_close(服务器昨收)/limit_up/limit_down/is_limit_up/is_limit_down。
            顶层另含 float_market_value_yi(最新流通市值,亿元)、float_shares_as_of(股本快照日)：
            按最新一根日K收盘价 × 最新流通股本计算，逐根历史市值不返回。
            count 默认120；stock_code 或 stock_name 二选一，优先 stock_code。
            """
            try:
                symbol = self._data_fetcher.resolve_stock_code(stock_code, stock_name)
                logger.info(f"获取日K线数据: {symbol}, 数量: {count}")
                result = self._data_fetcher.get_daily_kline(symbol, count, stock_name=stock_name or "")
                return json.dumps(result, ensure_ascii=False)
            except Exception as e:
                logger.error(f"获取日K线数据失败: {e}")
                return json.dumps({"error": str(e)}, ensure_ascii=False)

        @self._tool(structured_output=False)
        def get_stock_quote(stock_code: str = "", stock_name: str = "") -> str:
            """
            获取股票实时行情（含 float_market_value_yi 流通市值亿元、float_shares_as_of 股本快照日）。
            stock_code 或 stock_name 二选一，优先 stock_code。
            """
            try:
                symbol = self._data_fetcher.resolve_stock_code(stock_code, stock_name)
                logger.info(f"获取股票实时行情: {symbol}")
                result = self._data_fetcher.get_realtime_quote(symbol)
                return json.dumps(result, ensure_ascii=False)
            except Exception as e:
                logger.error(f"获取股票实时行情失败: {e}")
                return json.dumps({"error": str(e)}, ensure_ascii=False)

        @self._tool(structured_output=False)
        def get_intraday_chart(stock_code: str = "", stock_name: str = "", date: str = "") -> str:
            """
            获取单只股票分时走势（价格曲线 + 均价线 + 每分钟成交量，当日/历史均可）。
            返回字段：prev_close(昨收)、time、price、avg_price(服务器均价线，历史分时为 null)、volume(手)、change_pct。
            顶层另含 float_market_value_yi(亿元)、float_shares_as_of(股本快照日)：
            当日流通市值按最后一个分时点价格计算，历史分时为空。
            date 格式 YYYY-MM-DD，留空=最近交易日。
            """
            try:
                symbol = self._data_fetcher.resolve_stock_code(stock_code, stock_name)
                logger.info(f"获取分时数据: {symbol}, 日期: {date or '最近交易日'}")
                result = self._data_fetcher.get_intraday_chart(symbol, date)
                return json.dumps(result, ensure_ascii=False)
            except Exception as e:
                logger.error(f"获取分时数据失败: {e}")
                return json.dumps({"error": str(e), "data": []}, ensure_ascii=False)

    def register_resources(self):
        """注册资源方法"""

        @self.mcp.resource("stock://service/info")
        def get_service_info() -> str:
            """
            获取服务信息

            Returns:
                包含服务信息的JSON字符串
            """
            return json.dumps(
                {
                    "name": self.name,
                    "version": self.version,
                    "features": [
                        "1分钟K线数据（单日K线形状、量能，服务器端前复权）",
                        "日K数据（含5/10/20日均线、涨跌停、服务器昨收）",
                        "分时走势（价格 + 服务器均价线 + 每分钟成交量）",
                        "最新流通市值（最新价 × 最新流通股本，亿元）",
                    ],
                    "data_source": "eltdx（通达信数据接口）",
                },
                ensure_ascii=False,
                indent=2,
            )

    def run(self, transport: str = "stdio"):
        """
        运行A股行情数据服务

        Args:
            transport: 传输方式
        """
        logger.info(f"启动A股行情数据服务，传输方式: {transport}")
        super().run(transport)
