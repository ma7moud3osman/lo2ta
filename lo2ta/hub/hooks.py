"""Hooks run after a worker reports a task (alerts, replies, search, deals, discovery)."""


def default_hooks():
    from lo2ta.hub.alerts.service import task_replies, watch_alerts
    from lo2ta.hub.deals import deal_hook
    from lo2ta.hub.discovery import probe_hook
    from lo2ta.hub.search import search_hook
    from lo2ta.hub.search_watches import stock_check_hook

    return [probe_hook, task_replies, watch_alerts, search_hook, deal_hook, stock_check_hook]
