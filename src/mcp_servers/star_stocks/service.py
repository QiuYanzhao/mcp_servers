"""
题材标志性个股（star_stocks）MCP 服务

按使用场景提供查询、新增、更新、删除工具。
数据结构为「炒作方向（题材）→ 个股」两层，不含细分方向。
"""

import logging
from datetime import date
from typing import Literal

from star_stocks.database import db_session
from star_stocks.models import ThemeStock
from star_stocks.schemas import (
    RhythmCellUpsert,
    RhythmNodeType,
    ThemeCreate,
    ThemeMcpUpdate,
    ThemeOut,
    ThemeStockCreate,
    ThemeStockMcpUpdate,
    ThemeStockOut,
    ThemeStockPatch,
    ThemeUpdate,
)
from star_stocks.services.mcp_query import McpQueryService
from star_stocks.services.rhythm import RhythmError, ThemeRhythmService
from star_stocks.services import (
    ThemeService,
    ThemeStockService,
)

from ..base import BaseMCPServer
from .helpers import err, ok

logger = logging.getLogger(__name__)

RoleType = Literal["main_line", "rotation", "normal"]
StockType = Literal["身位板", "中军", "空间龙"]


class StarStocksService(BaseMCPServer):
    """star_stocks 数据维护 MCP 服务。"""

    def __init__(self):
        super().__init__("star-stocks", "2.4.0")
        self.register_tools()
        logger.info("star_stocks MCP 服务初始化完成")

    def register_tools(self):
        # ── 查询 ──

        @self._tool()
        def list_main_rotation_trees() -> str:
            """
            查询主线与轮动题材的完整树（题材 → 个股）。
            主线在前、轮动在后；个股按评分降序（只读）。
            """
            try:
                with db_session() as db:
                    data = McpQueryService.list_main_rotation_trees(db)
                    return ok(data)
            except Exception as e:
                logger.exception("list_main_rotation_trees failed")
                return err(str(e))

        @self._tool()
        def get_theme_tree(theme_id: int) -> str:
            """
            查询指定题材的完整树（题材 → 个股）。
            个股按评分降序（只读）。
            """
            try:
                with db_session() as db:
                    tree = McpQueryService.get_theme_tree(db, theme_id)
                    if not tree:
                        return err(f"题材 {theme_id} 不存在")
                    return ok(tree)
            except Exception as e:
                logger.exception("get_theme_tree failed")
                return err(str(e))

        @self._tool()
        def list_limit_up_pools() -> str:
            """
            查询涨停股池列表（按进行中优先、发酵日倒序）。
            每个池返回 pool_id、股池名称、匹配的涨停原因 match_themes（列表，可能多个）、
            发酵日 ferment_date（区分同一题材的不同炒作轮次）、建池涨停家数、最近同步家数、
            池内个股数、已加入人气股池数、启停与最近运行状态。
            """
            try:
                with db_session() as db:
                    return ok(McpQueryService.list_limit_up_pools(db))
            except Exception as e:
                logger.exception("list_limit_up_pools failed")
                return err(str(e))

        @self._tool()
        def list_limit_up_pool_stocks(pool_id: int, limit: int = 10) -> str:
            """
            查询指定涨停股池内的个股，按累计涨幅从大到小排序（无价格的排最后，同涨幅按代码升序）。
            返回个股名称、代码、基准日（base_date）、累计涨幅（cumulative_pct，百分数）、
            是否已加入人气股池（added_to_popular）。
            limit 为单次返回条数，默认 10，取值 1~200；截取按上述排序进行，翻页时顺序稳定。
            """
            try:
                with db_session() as db:
                    stocks = McpQueryService.list_limit_up_pool_stocks(db, pool_id, limit)
                    if stocks is None:
                        return err(f"涨停股池 {pool_id} 不存在")
                    return ok(stocks)
            except Exception as e:
                logger.exception("list_limit_up_pool_stocks failed")
                return err(str(e))

        @self._tool()
        def list_midforce_pools() -> str:
            """
            查询中军股池题材列表（按排序号）。
            每个题材返回 theme_id、题材名、个股数、已加入人气股池数、备注。
            """
            try:
                with db_session() as db:
                    return ok(McpQueryService.list_midforce_pools(db))
            except Exception as e:
                logger.exception("list_midforce_pools failed")
                return err(str(e))

        @self._tool()
        def list_midforce_pool_stocks(theme_id: int) -> str:
            """
            查询指定中军股池题材下的个股，仅返回个股名称与代码。
            """
            try:
                with db_session() as db:
                    stocks = McpQueryService.list_midforce_pool_stocks(db, theme_id)
                    if stocks is None:
                        return err(f"中军题材 {theme_id} 不存在")
                    return ok(stocks)
            except Exception as e:
                logger.exception("list_midforce_pool_stocks failed")
                return err(str(e))

        # ── 新增 ──

        @self._tool()
        def create_theme(
            name: str,
            role_type: RoleType = "normal",
            rotation_rank: int | None = None,
            summary: str | None = None,
        ) -> str:
            """新增炒作方向（题材）。"""
            try:
                data = ThemeCreate(
                    name=name,
                    role_type=role_type,
                    rotation_rank=rotation_rank,
                    summary=summary,
                )
                with db_session() as db:
                    theme = ThemeService.create_theme(db, data)
                    return ok(ThemeOut.model_validate(theme))
            except Exception as e:
                logger.exception("create_theme failed")
                return err(str(e))

        @self._tool()
        def create_theme_stock(
            theme_id: int,
            code: str,
            name: str,
            stock_type: StockType | None = None,
            is_distinctive: bool = False,
            remark: str | None = None,
        ) -> str:
            """向指定题材下新增个股（不可设置评分）；stock_type 留空 = 普通人气股（角色为空）。"""
            try:
                data = ThemeStockCreate(
                    theme_id=theme_id,
                    code=code,
                    name=name,
                    stock_type=stock_type,
                    is_distinctive=is_distinctive,
                    remark=remark,
                )
                with db_session() as db:
                    entry = ThemeStockService.create(db, data)
                    return ok(ThemeStockOut.model_validate(entry))
            except Exception as e:
                logger.exception("create_theme_stock failed")
                return err(str(e))

        # ── 更新 ──

        @self._tool()
        def update_theme(
            theme_id: int,
            role_type: RoleType | None = None,
            summary: str | None = None,
        ) -> str:
            """更新题材：仅允许修改角色（role_type）与摘要（summary/备注）。"""
            try:
                if role_type is None and summary is None:
                    return err("请至少提供 role_type 或 summary")
                data = ThemeMcpUpdate(role_type=role_type, summary=summary)
                patch = ThemeUpdate(**data.model_dump(exclude_unset=True))
                with db_session() as db:
                    theme = ThemeService.get_theme(db, theme_id)
                    if not theme:
                        return err(f"题材 {theme_id} 不存在")
                    theme = ThemeService.update_theme(db, theme, patch)
                    return ok(ThemeOut.model_validate(theme))
            except Exception as e:
                logger.exception("update_theme failed")
                return err(str(e))

        @self._tool()
        def update_theme_stock(
            entry_id: int,
            stock_type: StockType | None = None,
            is_distinctive: bool | None = None,
            remark: str | None = None,
        ) -> str:
            """更新个股：仅允许修改备注、角色、是否最具辨识度（不可修改评分）。"""
            try:
                fields = {
                    "stock_type": stock_type,
                    "is_distinctive": is_distinctive,
                    "remark": remark,
                }
                payload = {k: v for k, v in fields.items() if v is not None}
                if not payload:
                    return err("请至少提供一个要更新的字段")
                data = ThemeStockMcpUpdate(**payload)
                patch = ThemeStockPatch(**data.model_dump(exclude_unset=True))
                with db_session() as db:
                    entry = db.get(ThemeStock, entry_id)
                    if not entry:
                        return err(f"个股条目 {entry_id} 不存在")
                    entry = ThemeStockService.patch(db, entry, patch)
                    return ok(ThemeStockOut.model_validate(entry))
            except Exception as e:
                logger.exception("update_theme_stock failed")
                return err(str(e))

        # ── 删除 ──

        @self._tool()
        def delete_theme_stock(entry_id: int) -> str:
            """删除题材下的指定个股条目（会归档到题材库）。"""
            try:
                with db_session() as db:
                    if not db.get(ThemeStock, entry_id):
                        return err(f"个股条目 {entry_id} 不存在")
                    ThemeStockService.delete(db, entry_id)
                    return ok({"deleted": True, "entry_id": entry_id})
            except Exception as e:
                logger.exception("delete_theme_stock failed")
                return err(str(e))

        @self._tool()
        def delete_theme(theme_id: int) -> str:
            """删除指定题材（一并删除其下关联个股）。"""
            try:
                with db_session() as db:
                    if not ThemeService.get_theme(db, theme_id):
                        return err(f"题材 {theme_id} 不存在")
                    ThemeService.delete_theme(db, theme_id)
                    return ok({"deleted": True, "theme_id": theme_id})
            except Exception as e:
                logger.exception("delete_theme failed")
                return err(str(e))

        # ── 行情节奏 ──

        @self._tool()
        def get_rotation_rhythm(days: int = 4, include_main_line: bool = False) -> str:
            """
            查询轮动题材近 N 个「有内容的交易日」的行情节奏（节点 + 内容），用于判断小周期位置。
            """
            try:
                with db_session() as db:
                    data = McpQueryService.get_rotation_rhythm(
                        db, days=days, include_main_line=include_main_line
                    )
                    return ok(data)
            except Exception as e:
                logger.exception("get_rotation_rhythm failed")
                return err(str(e))

        @self._tool()
        def save_rhythm_cell(
            trade_date: str,
            theme: str,
            node: RhythmNodeType,
            content: str,
        ) -> str:
            """
            写入或覆盖某题材某交易日的行情节奏（同一日期同一题材唯一，重复写入即覆盖）。
            """
            try:
                data = RhythmCellUpsert(
                    trade_date=date.fromisoformat(trade_date.strip()),
                    theme=theme,
                    node=node,
                    content=content,
                )
            except ValueError as e:
                return err(f"参数校验失败：{e}")
            try:
                with db_session() as db:
                    return ok(ThemeRhythmService.upsert(db, data))
            except RhythmError as e:
                return err(str(e))
            except Exception as e:
                logger.exception("save_rhythm_cell failed")
                return err(str(e))
