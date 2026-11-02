"""US regular-session times converted through IANA rules, including DST."""
from datetime import datetime,time,timedelta
from zoneinfo import ZoneInfo


def post_us_close_time(taipei_day,offset_minutes=15):
    us_day=taipei_day-timedelta(days=1)
    close=datetime.combine(us_day,time(16),ZoneInfo('America/New_York'))
    return (close.astimezone(ZoneInfo('Asia/Taipei'))+timedelta(minutes=offset_minutes)).strftime('%H:%M')


def close_info(taipei_day):
    return {'us_timezone':'America/New_York','normal_us_close':'16:00','post_close_sync_time':post_us_close_time(taipei_day),
        'note':'夏令一般收盤為台灣隔日04:00，冬令05:00；休市使用最近已完成交易日，免費來源到齊時間仍須核對。'}
