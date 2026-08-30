"""推送服务与复盘推送单元测试。

- push_service：无配置静默、渠道选择逻辑（mock requests，不联网）
- review_push_service：复盘文本结构完整（各段落标题）
"""
from unittest import mock

from app.services.push_service import push_message


class TestPushService:
    @mock.patch("app.services.push_service._settings")
    def test_no_config_silent(self, mock_settings):
        """无任何推送配置：静默返回全 False，不抛异常。"""
        s = mock.MagicMock()
        s.wecom_webhook = ""
        s.pushplus_token = ""
        s.serverchan_key = ""
        s.wxpusher_token = ""
        s.wxpusher_uid = ""
        mock_settings.return_value = s
        result = push_message("测试", "内容")
        assert result == {"wecom": False, "pushplus": False, "serverchan": False, "wxpusher": False}

    @mock.patch("app.services.push_service._settings")
    @mock.patch("app.services.push_service.requests.post")
    def test_pushplus_only(self, mock_post, mock_settings):
        """仅配置 PushPlus：只调用 PushPlus，其余跳过。"""
        s = mock.MagicMock()
        s.wecom_webhook = ""
        s.pushplus_token = "test-token"
        s.serverchan_key = ""
        s.wxpusher_token = ""
        s.wxpusher_uid = ""
        mock_settings.return_value = s
        mock_post.return_value.json.return_value = {"code": 200, "msg": "ok"}
        result = push_message("标题", "内容")
        assert result["pushplus"] is True
        assert result["wecom"] is False
        # PushPlus 被调用一次
        mock_post.assert_called_once()
        args, kwargs = mock_post.call_args
        assert args[0] == "https://www.pushplus.plus/send"
        assert kwargs["json"]["token"] == "test-token"
        assert kwargs["json"]["title"] == "标题"

    @mock.patch("app.services.push_service._settings")
    @mock.patch("app.services.push_service.requests.post")
    def test_serverchan(self, mock_post, mock_settings):
        s = mock.MagicMock()
        s.wecom_webhook = ""
        s.pushplus_token = ""
        s.serverchan_key = "SCT-123"
        s.wxpusher_token = ""
        s.wxpusher_uid = ""
        mock_settings.return_value = s
        mock_post.return_value.json.return_value = {"code": 0}
        result = push_message("标题", "内容")
        assert result["serverchan"] is True
        args, kwargs = mock_post.call_args
        assert args[0] == "https://sctapi.ftqq.com/SCT-123.send"
        assert kwargs["data"]["title"] == "标题"

    @mock.patch("app.services.push_service._settings")
    @mock.patch("app.services.push_service.requests.post")
    def test_wecom_failure_does_not_block(self, mock_post, mock_settings):
        """企微失败不影响 PushPlus 成功。"""
        s = mock.MagicMock()
        s.wecom_webhook = "https://qyapi.weixin.qq.com/webhook"
        s.pushplus_token = "test-token"
        s.serverchan_key = ""
        s.wxpusher_token = ""
        s.wxpusher_uid = ""
        mock_settings.return_value = s

        def side_effect(*args, **kwargs):
            m = mock.MagicMock()
            if "qyapi" in args[0]:
                raise ConnectionError("wecom down")
            m.json.return_value = {"code": 200}
            return m

        mock_post.side_effect = side_effect
        result = push_message("标题", "内容")
        assert result["wecom"] is False
        assert result["pushplus"] is True


class TestReviewText:
    def test_review_structure(self):
        """复盘文本包含四段核心内容。"""
        from app.services.review_push_service import build_review_text

        text = build_review_text()
        assert "每日复盘" in text
        assert "今日行情" in text
        assert "后市预测" in text
        assert "胜率判定点" in text
        assert "建仓建议" in text
        assert "不构成投资建议" in text
