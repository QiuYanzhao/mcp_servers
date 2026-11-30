"""star_stocks MCP 服务测试。"""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

from mcp_servers.star_stocks.service import StarStocksService

EXPECTED_TOOLS = {
    "list_main_rotation_trees",
    "get_theme_tree",
    "create_theme",
    "create_theme_stock",
    "update_theme",
    "update_theme_stock",
    "delete_theme_stock",
    "delete_theme",
}


class TestStarStocksService:
    def test_init_registers_expected_tools(self):
        service = StarStocksService()
        assert service.name == "star-stocks"
        registered = set(service.mcp._tool_manager._tools.keys())
        assert registered == EXPECTED_TOOLS

    def test_sub_direction_tools_are_gone(self):
        """细分方向已下线，相关工具不应再注册。"""
        service = StarStocksService()
        registered = set(service.mcp._tool_manager._tools.keys())
        for name in (
            "list_themes_with_sub_directions",
            "create_sub_direction",
            "delete_sub_direction",
        ):
            assert name not in registered

    @patch("mcp_servers.star_stocks.service.db_session")
    def test_list_main_rotation_trees_empty(self, mock_db_session):
        mock_db = MagicMock()
        mock_db_session.return_value.__enter__.return_value = mock_db

        with patch(
            "mcp_servers.star_stocks.service.McpQueryService.list_main_rotation_trees",
            return_value=[],
        ):
            service = StarStocksService()
            fn = service.mcp._tool_manager._tools["list_main_rotation_trees"].fn
            result = fn()
            assert result.strip() == "[]"

    @patch("mcp_servers.star_stocks.service.db_session")
    def test_get_theme_tree_not_found(self, mock_db_session):
        mock_db = MagicMock()
        mock_db_session.return_value.__enter__.return_value = mock_db

        with patch(
            "mcp_servers.star_stocks.service.McpQueryService.get_theme_tree",
            return_value=None,
        ):
            service = StarStocksService()
            fn = service.mcp._tool_manager._tools["get_theme_tree"].fn
            result = fn(theme_id=999)
            assert '"error"' in result
            assert "不存在" in result

    def test_create_theme_stock_schema_requires_theme_id(self):
        """个股必须挂题材：入参 schema 中 theme_id 必填、无 sub_direction_id。"""
        service = StarStocksService()
        params = service.mcp._tool_manager._tools["create_theme_stock"].parameters

        assert "theme_id" in params["required"]
        assert "sub_direction_id" not in params["properties"]
        assert params["properties"]["stock_type"]["enum"] == ["身位板", "中军", "空间龙"]

    @patch("mcp_servers.star_stocks.service.db_session")
    def test_create_theme_stock_rejects_legacy_role(self, mock_db_session):
        """旧角色枚举（权重/身位股/人气股/涨停个股）不再接受。"""
        mock_db = MagicMock()
        mock_db_session.return_value.__enter__.return_value = mock_db

        service = StarStocksService()
        fn = service.mcp._tool_manager._tools["create_theme_stock"].fn
        result = fn(theme_id=1, stock_type="人气股", code="600519", name="贵州茅台")
        payload = json.loads(result)
        assert "error" in payload


def test_start_script_exists():
    root = Path(__file__).resolve().parents[1]
    assert (root / "start_star_stocks_service.py").exists()
