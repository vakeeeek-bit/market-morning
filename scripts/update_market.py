import json
import math
import time
import argparse
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
import yfinance as yf


SYMBOLS = {
    "sp500": {"name": "S&P500", "ticker": "^GSPC"},
    "nasdaq": {"name": "NASDAQ総合", "ticker": "^IXIC"},
    "nasdaq100": {"name": "NASDAQ100", "ticker": "^NDX"},
    "sox": {"name": "PHLX半導体株指数（SOX）", "ticker": "^SOX"},
    "dow": {"name": "NYダウ", "ticker": "^DJI"},
    "russell2000": {"name": "Russell2000", "ticker": "^RUT"},
    "nikkei225": {"name": "日経225", "ticker": "^N225"},
    "topix": {"name": "TOPIX参考（1306 ETF）", "ticker": "1306.T"},
    "dxy": {"name": "DXY", "ticker": "DX-Y.NYB"},
    "usdjpy": {"name": "USD/JPY", "ticker": "JPY=X"},
    "eurusd": {"name": "EUR/USD", "ticker": "EURUSD=X"},
    "us10y": {"name": "米10年債利回り", "ticker": "^TNX"},
    "vix": {"name": "VIX", "ticker": "^VIX"},
    "sector_xlc": {"name": "米コミュニケーション・サービス（XLC）", "ticker": "XLC"},
    "sector_xly": {"name": "米一般消費財（XLY）", "ticker": "XLY"},
    "sector_xlp": {"name": "米生活必需品（XLP）", "ticker": "XLP"},
    "sector_xle": {"name": "米エネルギー（XLE）", "ticker": "XLE"},
    "sector_xlf": {"name": "米金融（XLF）", "ticker": "XLF"},
    "sector_xlv": {"name": "米ヘルスケア（XLV）", "ticker": "XLV"},
    "sector_xli": {"name": "米資本財（XLI）", "ticker": "XLI"},
    "sector_xlb": {"name": "米素材（XLB）", "ticker": "XLB"},
    "sector_xlre": {"name": "米不動産（XLRE）", "ticker": "XLRE"},
    "sector_xlk": {"name": "米情報技術（XLK）", "ticker": "XLK"},
    "sector_xlu": {"name": "米公益（XLU）", "ticker": "XLU"},
    "gold": {"name": "Gold", "ticker": "GC=F"},
    "silver": {"name": "Silver", "ticker": "SI=F"},
    "copper": {"name": "Copper", "ticker": "HG=F"},
    "wti": {"name": "WTI", "ticker": "CL=F"},
    "brent": {"name": "Brent", "ticker": "BZ=F"},
    "btc": {"name": "BTC", "ticker": "BTC-USD"},
    "eth": {"name": "ETH", "ticker": "ETH-USD"},
}

CLOSED_SESSION_FUTURES = {"GC=F", "SI=F", "HG=F", "CL=F", "BZ=F"}


CALENDAR = json.loads((Path(__file__).resolve().parents[1] / "data/trading-calendar.json").read_text())
US_CASH = {info["ticker"] for key, info in SYMBOLS.items()
           if key.startswith("sector_") or key in {"sp500", "nasdaq", "nasdaq100", "dow", "sox", "russell2000"}}


def session_limit(symbol, now):
    """Only apply equity closing times to the 19 equity series."""
    if symbol in {"^N225", "1306.T"}:
        venue, zone = "JPX", "Asia/Tokyo"
    elif symbol in US_CASH:
        venue, zone = "NYSE", "America/New_York"
    else:
        return None
    local = now.astimezone(ZoneInfo(zone))
    day = local.date()
    if day.year not in CALENDAR["years"]:
        return None
    close = (15, 30) if venue == "JPX" else (
        (13, 0) if day.isoformat() in CALENDAR["NYSE_half"] else (16, 0))
    if (local.hour, local.minute) < close:
        day -= timedelta(days=1)
    while day.weekday() >= 5 or day.isoformat() in CALENDAR[venue]:
        day -= timedelta(days=1)
    return day if day.year in CALENDAR["years"] else None


def check_cash_close(info, row, now):
    """Retry a lagging daily close once. Never relabel the old quote."""
    limit = session_limit(info["ticker"], now)
    if not limit or row.get("status") != "取得成功":
        return row
    expected = limit.isoformat()
    if row.get("market_date") == expected:
        return row
    if row.get("retrieval_method") != "Yahoo chart individual fallback":
        try:
            other = chart_fallback(info)
            if (other["market_date"] == expected and other["previous_market_date"] < expected
                    and other["ticker"] == info["ticker"]):
                return other
        except (ValueError, KeyError, TypeError, IndexError, requests.RequestException):
            pass
    if not row.get("market_date") or row["market_date"] > expected:
        return empty_market(info, "取得失敗", "確定可能な市場日より先の価格を除外")
    note = f"基準日 {row['market_date']} ｜ 直近終値日 {expected} のデータは更新待ち"
    return dict(row, expected_market_date=expected, stale_reason=note, display_note=note)


def completed_daily_history(hist, symbol, now=None):
    """Exclude unfinished daily bars even when Yahoo populates Close intraday."""
    now = now or datetime.now(ZoneInfo("UTC"))
    limit = session_limit(symbol, now)
    if limit:
        return hist[[index.date() <= limit for index in hist.index]]
    is_japan = symbol == "^N225" or symbol.endswith(".T")
    is_us_cash = symbol.startswith("^") or symbol in {
        info["ticker"] for key, info in SYMBOLS.items() if key.startswith("sector_")
    }
    zone = ZoneInfo("Asia/Tokyo" if is_japan else "America/New_York")
    local_now = now.astimezone(zone)
    cutoff = (15, 30) if is_japan else (16, 15)
    if is_japan or is_us_cash:
        return hist[[index.date() < local_now.date() or
                     (index.date() == local_now.date() and
                      (local_now.hour, local_now.minute) >= cutoff)
                     for index in hist.index]]
    # FX/crypto/continuous futures have provider-specific session boundaries.
    # Conservatively omit the current provider-local date instead of calling a
    # live observation an official close or settlement.
    provider_zone = hist.index.tz or ZoneInfo("UTC")
    provider_today = now.astimezone(provider_zone).date()
    return hist[[index.date() < provider_today for index in hist.index]]


def empty_market(info, status, error=None):
    result = {
        "name": info["name"],
        "ticker": info["ticker"],
        "price": None,
        "previous": None,
        "change": None,
        "change_pct": None,
        "status": status,
        "market_date": None,
        "previous_market_date": None,
    }
    if error:
        result["error"] = error
    return result


def finite_float(value, label):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{label}が有効な数値ではありません")
    return number


def chart_fallback(info):
    """Fetch one symbol directly when yfinance's normal path is throttled."""
    from urllib.parse import quote

    symbol = quote(info["ticker"], safe="")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
    response = requests.get(
        url,
        params={"range": "10d", "interval": "1d", "events": "history"},
        headers={"User-Agent": "Mozilla/5.0 MarketMorning/1.0"},
        timeout=20,
    )
    response.raise_for_status()
    payload = response.json()["chart"]["result"][0]
    timestamps = payload.get("timestamp", [])
    closes = payload.get("indicators", {}).get("quote", [{}])[0].get("close", [])
    exchange_zone = ZoneInfo(payload.get("meta", {}).get("exchangeTimezoneName", "UTC"))
    local_now = datetime.now(ZoneInfo("UTC")).astimezone(exchange_zone)
    is_japan = info["ticker"] == "^N225" or info["ticker"].endswith(".T")
    is_cash_index = info["ticker"].startswith("^")
    cutoff = (15, 30) if is_japan else (16, 15)
    limit = session_limit(info["ticker"], local_now)
    rows = []
    for timestamp, close in zip(timestamps, closes):
        if close is None:
            continue
        item_time = datetime.fromtimestamp(timestamp, exchange_zone)
        if limit:
            if item_time.date() > limit:
                continue
        elif is_japan or is_cash_index:
            if item_time.date() == local_now.date() and (local_now.hour, local_now.minute) < cutoff:
                continue
        elif item_time.date() >= local_now.date():
            continue
        day = item_time.date().isoformat()
        rows.append((day, finite_float(close, "代替取得終値")))
    if len(rows) < 2:
        raise ValueError("代替取得でも確定日足が2件未満です")
    previous, latest = rows[-2], rows[-1]
    change = latest[1] - previous[1]
    return {
        "name": info["name"],
        "ticker": info["ticker"],
        "price": round(latest[1], 4),
        "previous": round(previous[1], 4),
        "change": round(change, 4),
        "change_pct": round(change / previous[1] * 100, 2) if previous[1] else None,
        "status": "取得成功",
        "market_date": latest[0],
        "previous_market_date": previous[0],
        "retrieval_method": "Yahoo chart individual fallback",
    }


def get_market_data(info, prior_snapshots=None):
    hist = None
    errors = []
    for attempt in range(3):
        try:
            ticker = yf.Ticker(info["ticker"])
            hist = ticker.history(period="7d", interval="1d")
            if not hist.empty:
                break
            errors.append("yfinance returned empty history")
        except Exception as error:
            errors.append(str(error))
        if attempt < 2:
            time.sleep((attempt + 1) * 2)

    if hist is None or hist.empty:
        try:
            return chart_fallback(info)
        except Exception as fallback_error:
            raise RuntimeError(
                "通常取得3回と個別chart代替取得に失敗: "
                + " | ".join([*errors, str(fallback_error)])
            ) from fallback_error

    if hist.empty or "Close" not in hist.columns:
        return empty_market(info, "確認できず")

    # 取引途中やデータ障害でCloseがNaNの行を除外する。
    hist = hist.dropna(subset=["Close"])
    hist = completed_daily_history(hist, info["ticker"])
    if len(hist) < 2:
        return empty_market(info, "確認できず")

    latest = hist.iloc[-1]
    previous = hist.iloc[-2]
    price = finite_float(latest["Close"], "最新終値")
    previous_price = finite_float(previous["Close"], "前日終値")
    latest_index = hist.index[-1]
    previous_index = hist.index[-2]
    latest_market_date = latest_index.strftime("%Y-%m-%d")
    previous_market_date = previous_index.strftime("%Y-%m-%d")

    if isinstance(prior_snapshots, dict):
        prior_snapshots = [prior_snapshots]

    # Yahoo can rewrite continuous-futures history when the front contract
    # rolls. Do not silently change an already validated closed-session value.
    if info["ticker"] in CLOSED_SESSION_FUTURES:
        for prior_snapshot in prior_snapshots or []:
            if not isinstance(prior_snapshot, dict):
                continue
            if (
                prior_snapshot.get("status") == "取得成功"
                and prior_snapshot.get("ticker") == info["ticker"]
                and prior_snapshot.get("market_date") == latest_market_date
                and isinstance(prior_snapshot.get("price"), (int, float))
                and isinstance(prior_snapshot.get("previous"), (int, float))
            ):
                result = dict(prior_snapshot)
                if not math.isclose(
                    price, float(prior_snapshot["price"]), rel_tol=0, abs_tol=1e-9
                ):
                    result["stability_note"] = (
                        "同一市場日の再取得値が変化したため、検証済みスナップショットを維持"
                    )
                return result

    # Yahooの短期履歴が中間営業日を一時的に欠落させる場合がある。
    # 直前に検証・保存した同一tickerの終値が履歴より新しければ、
    # それを前日終値として使い、複数日変化を「前日比」と誤表示しない。
    candidates = []
    for prior_snapshot in prior_snapshots or []:
        if not isinstance(prior_snapshot, dict):
            continue
        prior_date = prior_snapshot.get("market_date")
        prior_price = prior_snapshot.get("price")
        if (
            prior_snapshot.get("status") == "取得成功"
            and prior_snapshot.get("ticker") == info["ticker"]
            and isinstance(prior_date, str)
            and previous_market_date < prior_date < latest_market_date
            and isinstance(prior_price, (int, float))
        ):
            candidates.append((prior_date, finite_float(prior_price, "保存済み前日終値")))
    if candidates:
        previous_market_date, previous_price = max(candidates, key=lambda item: item[0])

    change = price - previous_price
    change_pct = (change / previous_price) * 100 if previous_price != 0 else None

    return {
        "name": info["name"],
        "ticker": info["ticker"],
        "price": round(price, 4),
        "previous": round(previous_price, 4),
        "change": round(change, 4),
        "change_pct": round(change_pct, 2) if change_pct is not None else None,
        "status": "取得成功",
        "market_date": latest_market_date,
        "previous_market_date": previous_market_date,
    }


def get_fred_treasury(series_id, name):
    import pandas as pd

    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
    df = pd.read_csv(url)

    if series_id not in df.columns or len(df.columns) < 2:
        raise ValueError(f"FRED {series_id} CSVの列を確認できません: {list(df.columns)}")

    date_column = df.columns[0]
    df[series_id] = pd.to_numeric(df[series_id], errors="coerce")
    df = df.dropna(subset=[series_id])

    if len(df) < 2:
        return {
            "name": name,
            "ticker": f"FRED:{series_id}",
            "price": None,
            "previous": None,
            "change": None,
            "change_pct": None,
            "status": "確認できず",
            "market_date": None,
            "previous_market_date": None,
        }

    latest = df.iloc[-1]
    previous = df.iloc[-2]
    price = finite_float(latest[series_id], f"{name}最新値")
    previous_price = finite_float(previous[series_id], f"{name}前日値")
    change = price - previous_price
    change_pct = (change / previous_price) * 100 if previous_price != 0 else None

    return {
        "name": name,
        "ticker": f"FRED:{series_id}",
        "price": round(price, 4),
        "previous": round(previous_price, 4),
        "change": round(change, 4),
        "change_pct": round(change_pct, 2) if change_pct is not None else None,
        "status": "取得成功",
        "market_date": str(latest[date_column]),
        "previous_market_date": str(previous[date_column]),
    }


def get_fred_2y():
    return get_fred_treasury("DGS2", "米2年債利回り")


def get_fred_10y():
    return get_fred_treasury("DGS10", "米10年債利回り")


def calculate_2s10s(us2y, us10y):
    if us2y.get("price") is None or us10y.get("price") is None:
        return {
            "name": "米2年-10年スプレッド",
            "value_pct_point": None,
            "value_bp": None,
            "previous_pct_point": None,
            "previous_bp": None,
            "change_bp": None,
            "curve": "確認できず",
            "status": "確認できず",
        }

    if (
        not us2y.get("market_date")
        or not us10y.get("market_date")
        or us2y["market_date"] != us10y["market_date"]
    ):
        return {
            "name": "米2年-10年スプレッド",
            "value_pct_point": None,
            "value_bp": None,
            "previous_pct_point": None,
            "previous_bp": None,
            "change_bp": None,
            "curve": "基準日不一致",
            "status": "基準日不一致",
            "us2y_market_date": us2y.get("market_date"),
            "us10y_market_date": us10y.get("market_date"),
            "formula": "米10年債利回り - 米2年債利回り",
        }

    current = us10y["price"] - us2y["price"]
    previous = None
    change_bp = None

    if us2y.get("previous") is not None and us10y.get("previous") is not None:
        previous = us10y["previous"] - us2y["previous"]
        change_bp = (current - previous) * 100

    curve = "順イールド" if current > 0 else "逆イールド" if current < 0 else "フラット"

    return {
        "name": "米2年-10年スプレッド",
        "value_pct_point": round(current, 4),
        "value_bp": round(current * 100, 1),
        "previous_pct_point": round(previous, 4) if previous is not None else None,
        "previous_bp": round(previous * 100, 1) if previous is not None else None,
        "change_bp": round(change_bp, 1) if change_bp is not None else None,
        "curve": curve,
        "status": "計算成功",
        "market_date": us2y["market_date"],
        "previous_market_date": (
            us2y.get("previous_market_date")
            if us2y.get("previous_market_date") == us10y.get("previous_market_date")
            else None
        ),
        "formula": "米10年債利回り - 米2年債利回り",
    }


def build_data_quality(markets):
    success = [key for key, item in markets.items() if item.get("status") == "取得成功"]
    failed = [key for key, item in markets.items() if item.get("status") != "取得成功"]
    result = {
        "total": len(markets),
        "success_count": len(success),
        "failed_count": len(failed),
        "success_rate_pct": round(len(success) / len(markets) * 100, 1) if markets else 0,
        "failed_keys": failed,
    }
    if failed:
        result["publication_status"] = "QUALIFIED"
        result["retrieval_attempts"] = [
            {
                "method": "yfinance通常取得を最大3回再試行",
                "result": "失敗系列のみYahoo個別chart APIへ切替",
            },
            {
                "method": "過去の検証済みスナップショットを照合",
                "result": "取得不能系列は元のmarket_dateを保持して前回値と明示",
            },
        ]
        result["limitations"] = [
            "取得不能系列は最新値として扱わず、各行のstatus・market_date・stale_reasonを確認",
            "取得不能系列に依存する方向判断は総合レポート側で保留または除外",
        ]
    else:
        result["publication_status"] = "PASS"
        result["retrieval_attempts"] = []
        result["limitations"] = []
    stale = [key for key, row in markets.items() if row.get("expected_market_date")
             and row.get("market_date") != row["expected_market_date"]]
    if stale:
        result["publication_status"] = "QUALIFIED"
        result["lagging_series"] = stale
        result["limitations"].append("直近終値日の未取得系列は前回の日付を表示: " + ", ".join(stale))
    return result


def preserve_prior_observation(row, key, previous_market_sets, checked_at):
    """Keep a dated, visibly stale verified value when every retry failed."""
    if row.get("price") is not None:
        return row
    for market_set in previous_market_sets:
        prior = market_set.get(key, {}) if isinstance(market_set, dict) else {}
        if isinstance(prior.get("price"), (int, float)) and prior.get("market_date"):
            saved = dict(prior)
            saved.update({
                "status": "取得不能・前回値維持",
                "retrieval_status": "failed",
                "last_checked_at": checked_at,
                "stale_reason": "通常取得3回と個別chart代替取得が失敗。最新値ではなく前回確認値を維持",
                "latest_attempt_error": row.get("error", "取得不能"),
            })
            return saved
    return row


def mark_fred_publication_lag(markets):
    """Explain a legitimate FRED publication delay without inventing a value."""
    us_equity_date = markets.get("sp500", {}).get("market_date")
    us2y = markets.get("us2y", {})
    us10y = markets.get("us10y", {})
    if (
        isinstance(us_equity_date, str)
        and isinstance(us2y.get("market_date"), str)
        and us2y["market_date"] < us_equity_date
    ):
        aligned = us2y.get("market_date") == us10y.get("market_date")
        note = (
            "FRED公表値は米株の市場日より1営業日古い。DGS2とDGS10は同一公表日のため"
            f"スプレッドを算出するが、米株{us_equity_date}と同日時点のカーブとは扱わない"
            if aligned else
            "FRED DGS2/DGS10の公表日が一致しないため、スプレッドは算出しない"
        )
        us2y["stale_reason"] = note
        if isinstance(us10y, dict):
            us10y["stale_reason"] = note


def refresh_treasury_curve(payload):
    markets = payload.setdefault("markets", {})
    markets["us2y"] = get_fred_2y()
    markets["us10y"] = get_fred_10y()
    mark_fred_publication_lag(markets)
    payload.setdefault("derived", {})["us_2s10s"] = calculate_2s10s(
        markets["us2y"], markets["us10y"]
    )
    return payload


def main(rates_only=False):
    now = datetime.now(ZoneInfo("Asia/Tokyo"))
    previous_market_sets = []
    market_path = Path("data/market.json")
    if market_path.exists():
        try:
            previous_market_sets.append(json.loads(market_path.read_text(encoding="utf-8")).get("markets", {}))
        except (json.JSONDecodeError, OSError):
            pass
    if rates_only:
        if not market_path.exists():
            raise RuntimeError("data/market.jsonがないため金利だけを更新できません")
        payload = json.loads(market_path.read_text(encoding="utf-8"))
        refresh_treasury_curve(payload)
        payload["updated_at"] = now.strftime("%Y-%m-%d %H:%M:%S")
        payload["data_quality"] = build_data_quality(payload.get("markets", {}))
        market_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        print("FRED DGS2/DGS10と2s10sを同一公表日で更新しました")
        return
    history_root = Path("data/history")
    for archive_path in sorted(history_root.glob("*/market.json"), reverse=True)[:7]:
        try:
            previous_market_sets.append(json.loads(archive_path.read_text(encoding="utf-8")).get("markets", {}))
        except (json.JSONDecodeError, OSError):
            continue
    result = {
        "updated_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        "timezone": "Asia/Tokyo",
        "source": "Yahoo Finance via yfinance for market closes; FRED DGS2/DGS10 for US Treasury yields",
        "notes": {
            "basis": "priceは各tickerの取得可能な最新日足Close。market_dateを必ず併記し、取引中値や日中高値として扱わない",
            "topix": "TOPIXそのものではなく1306.T（TOPIX連動ETF）を参考値として使用",
            "sox": "^SOXをPHLX半導体株指数の参考終値として使用",
            "us_sectors": "S&P500の11業種そのものではなく、各Sector SPDR ETFの日足終値をセクター強弱の参考値として使用",
            "us10y": "米10年債利回りはFRED DGS10を使用",
            "us2y": "米2年債利回りはFRED DGS2を使用",
            "us_2s10s": "同じFRED公表日のDGS10 - DGS2。基準日が一致しない場合は算出しない",
            "vix": "^VIXをVIX指数として使用",
        },
        "markets": {},
        "derived": {},
        "data_quality": {},
    }

    for key, info in SYMBOLS.items():
        try:
            result["markets"][key] = get_market_data(
                info,
                [market_set.get(key) for market_set in previous_market_sets],
            )
            result["markets"][key] = check_cash_close(info, result["markets"][key], now)
        except Exception as error:
            result["markets"][key] = empty_market(info, "取得失敗", str(error))

    try:
        result["markets"]["us2y"] = get_fred_2y()
    except Exception as error:
        result["markets"]["us2y"] = {
            "name": "米2年債利回り",
            "ticker": "FRED:DGS2",
            "price": None,
            "previous": None,
            "change": None,
            "change_pct": None,
            "status": "取得失敗",
            "market_date": None,
            "previous_market_date": None,
            "error": str(error),
        }

    try:
        result["markets"]["us10y"] = get_fred_10y()
    except Exception as error:
        result["markets"]["us10y"] = {
            "name": "米10年債利回り",
            "ticker": "FRED:DGS10",
            "price": None,
            "previous": None,
            "change": None,
            "change_pct": None,
            "status": "取得失敗",
            "market_date": None,
            "previous_market_date": None,
            "error": str(error),
        }

    mark_fred_publication_lag(result["markets"])

    checked_at = now.isoformat(timespec="seconds")
    for key, row in list(result["markets"].items()):
        result["markets"][key] = preserve_prior_observation(
            row, key, previous_market_sets, checked_at
        )

    result["derived"]["us_2s10s"] = calculate_2s10s(
        result["markets"]["us2y"],
        result["markets"]["us10y"],
    )
    result["data_quality"] = build_data_quality(result["markets"])

    # A broad provider outage still blocks replacement; a bounded failure is
    # published as QUALIFIED with stale values visibly identified.
    core = ("sp500", "nasdaq", "nasdaq100", "sox", "dow", "russell2000", "vix")
    failed_core = [
        key for key in core
        if result["markets"][key].get("status") != "取得成功"
    ]
    if failed_core:
        attempt = Path("data/collection-attempts")
        attempt.mkdir(parents=True, exist_ok=True)
        (attempt / f"{datetime.now(ZoneInfo('Asia/Tokyo')).date()}-market.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
    currently_fresh_core = [
        key for key in core if result["markets"][key].get("status") == "取得成功"
    ]
    if len(currently_fresh_core) < 5 or not any(
        key in currently_fresh_core for key in ("sp500", "nasdaq", "dow")
    ):
        raise RuntimeError(
            "主要指数の新規取得が不足。既存market.jsonを保持し、試行を別保存しました"
        )

    with open("data/market.json", "w", encoding="utf-8") as file:
        json.dump(
            result,
            file,
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rates-only", action="store_true")
    args = parser.parse_args()
    main(rates_only=args.rates_only)
