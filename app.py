from io import StringIO
import os
from datetime import datetime, timedelta
import pandas as pd
import requests
import streamlit as st

# Set page configuration
st.set_page_config(
    page_title="שערי חליפין - בנק ישראל",
    page_icon="💱",
    layout="wide",
)

# Main title
st.title("💱 הורדת שערי חליפין מבנק ישראל")
st.markdown("---")

# Sidebar for filters
st.sidebar.header("🔧 הגדרות סינון")

# Base Currency selection
st.sidebar.subheader("בחירת Base Currency")
available_base_currencies = ["ILS", "USD"]
selected_base_currencies = st.sidebar.multiselect(
    "בחר Base Currency:",
    available_base_currencies,
    default=["ILS", "USD"],
    help="בחר את המטבעות הבסיסיים",
)

# Source Currency selection with mapping to SDMX codes
st.sidebar.subheader("בחירת Source Currency")
currency_mapping = {
    "USD": "RER_USD_ILS",
    "EUR": "RER_EUR_ILS",
    "GBP": "RER_GBP_ILS",
    "CHF": "RER_CHF_ILS",
    "JPY": "RER_JPY_ILS",
    "CAD": "RER_CAD_ILS",
    "AUD": "RER_AUD_ILS",
    "NOK": "RER_NOK_ILS",
    "SEK": "RER_SEK_ILS",
    "DKK": "RER_DKK_ILS",
}

available_currencies = list(currency_mapping.keys())
selected_currencies = st.sidebar.multiselect(
    "בחר מטבעות מקור:",
    available_currencies,
    default=["USD", "EUR", "GBP"],
    help="בחר את המטבעות שברצונך לכלול בקובץ",
)

# Date range selection
st.sidebar.subheader("טווח תאריכים")
col1, col2 = st.sidebar.columns(2)
with col1:
    start_date = st.date_input(
        "מתאריך:",
        datetime.now() - timedelta(days=30),
        help="תאריך התחלה",
    )
with col2:
    end_date = st.date_input(
        "עד תאריך:",
        datetime.now(),
        help="תאריך סיום",
    )

# Technical / debug options
show_debug = st.sidebar.checkbox("🔍 הצג מידע טכני (לפיתוח)", value=False)
include_data_type_filter = True
if show_debug:
    include_data_type_filter = st.sidebar.checkbox(
        "כלול פרמטר c[DATA_TYPE]=OF00",
        value=True,
        help="כבה לבדיקה אם שרת בנק ישראל מחזיר 404 עם הפרמטר",
    )

# Download button
download_button = st.sidebar.button(
    "📥 הורד נתונים",
    type="primary",
    use_container_width=True,
)


# Bank of Israel series database (Fusion Edge Server, SDMX REST).
# The official API guide uses the edge.boi.gov.il host; edge.boi.org.il is the
# older host and is kept only as a fallback.
BOI_HOSTS = [
    "https://edge.boi.gov.il",
    "https://edge.boi.org.il",
]
BOI_EXR_PATH = (
    "/FusionEdgeServer/sdmx/v2/data/dataflow/BOI.STATISTICS/EXR/1.0"
)
REQUIRED_COLUMNS = ["TIME_PERIOD", "SERIES_CODE", "OBS_VALUE"]
# Browser-like headers: the BOI web layer answers a generic HTML error page
# (HTTP 404) to some non-browser clients.
BOI_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "text/csv,*/*;q=0.8",
    "Accept-Language": "he-IL,he;q=0.9,en;q=0.8",
}


def _boi_get(host, suffix, params, debug_info, label):
    """Single GET against the BOI EXR dataflow. Returns a DataFrame or None."""
    url = f"{host}{BOI_EXR_PATH}{suffix}"
    attempt = {"strategy": label, "host": host}
    debug_info["attempts"].append(attempt)
    try:
        response = requests.get(
            url, params=params, headers=BOI_HEADERS, timeout=20
        )
    except requests.exceptions.RequestException as e:
        attempt["error"] = str(e)
        return None

    attempt["request_url"] = response.url
    attempt["status_code"] = response.status_code
    debug_info["request_url"] = response.url
    debug_info["status_code"] = response.status_code
    if response.status_code != 200:
        attempt["body_snippet"] = response.text[:200]
        return None
    try:
        return pd.read_csv(StringIO(response.text))
    except Exception as e:
        attempt["error"] = f"CSV parse error: {e}"
        return None


def fetch_exchange_rates(
    selected_currencies,
    start_date,
    end_date,
    include_data_type_filter=True,
):
    """
    Fetch exchange rates from Bank of Israel SDMX API.

    For each host, tries three request shapes in order:
      1. one request per series (the form used in BOI's own examples)
      2. one request with c[SERIES_CODE]=a,b,c
      3. one request with a comma-separated series list in the path
    Every attempt is recorded in debug_info["attempts"].
    """
    debug_info = {"attempts": []}
    try:
        codes = [
            currency_mapping[curr].strip()
            for curr in selected_currencies
            if curr in currency_mapping
        ]
        if not codes:
            return None, "לא נבחרו מטבעות תקינים", debug_info

        base_params = {
            "format": "csv",
            "startperiod": start_date.strftime("%Y-%m-%d"),
            "endperiod": end_date.strftime("%Y-%m-%d"),
        }
        if include_data_type_filter:
            base_params["c[DATA_TYPE]"] = "OF00"

        for host in BOI_HOSTS:
            # 1. One request per series
            frames = []
            all_ok = True
            for code in codes:
                df = _boi_get(host, f"/{code}", base_params, debug_info, "single-series")
                if df is None:
                    all_ok = False
                    break
                if not df.empty:
                    frames.append(df)
            if all_ok:
                if frames:
                    result = pd.concat(frames, ignore_index=True).drop_duplicates()
                    return result, None, debug_info
                return None, "השרת ענה אך אין נתונים בטווח התאריכים שנבחר", debug_info

            # 2. c[SERIES_CODE] filter on the dataflow root
            params = dict(base_params)
            params["c[SERIES_CODE]"] = ",".join(codes)
            df = _boi_get(host, "/", params, debug_info, "series-code-filter")
            if df is not None and not df.empty:
                return df, None, debug_info

            # 3. Comma-separated series list in the path
            df = _boi_get(
                host, "/" + ",".join(codes), base_params, debug_info, "path-list"
            )
            if df is not None and not df.empty:
                return df, None, debug_info

        last_status = debug_info.get("status_code")
        details = (
            "שגיאה בחיבור לשרת בנק ישראל: כל הניסיונות נכשלו"
            f" (סטטוס אחרון: {last_status}). פרטים מלאים במידע הטכני."
        )
        if debug_info.get("request_url"):
            details += f"\nURL: {debug_info['request_url']}"
        return None, details, debug_info

    except Exception as e:
        return None, f"שגיאה בעיבוד הנתונים: {str(e)}", debug_info


def process_exchange_data(df, selected_currencies, selected_base_currencies):
    """
    Process the exchange rates data from SDMX API to create Base/Source currency structure
    """
    try:
        if df.empty:
            return None, "לא התקבלו נתונים"

        missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
        if missing:
            return None, (
                f"עמודות חסרות בתשובת השרת: {', '.join(missing)}. "
                f"עמודות שהתקבלו: {', '.join(map(str, df.columns))}"
            )

        # Convert TIME_PERIOD to datetime
        df["DATE"] = pd.to_datetime(df["TIME_PERIOD"])

        # Extract currency from SERIES_CODE (e.g., RER_USD_ILS -> USD)
        df["SOURCE_CURRENCY"] = df["SERIES_CODE"].str.extract(
            r"RER_([A-Z]{3})_ILS"
        )

        # Rename OBS_VALUE to RATE for clarity
        df["RATE_VS_ILS"] = pd.to_numeric(df["OBS_VALUE"], errors="coerce")

        # Filter for selected currencies
        df_filtered = df[df["SOURCE_CURRENCY"].isin(selected_currencies)].copy()

        # Create the final structured dataframe
        result_rows = []

        # Get USD rates for calculation
        usd_data = df_filtered[df_filtered["SOURCE_CURRENCY"] == "USD"][
            ["DATE", "RATE_VS_ILS"]
        ].copy()
        usd_data.columns = ["DATE", "USD_RATE"]

        # Get unique dates for processing
        unique_dates = df_filtered["DATE"].unique()

        # Create all source currencies list (including ILS)
        all_source_currencies = list(set(selected_currencies + ["ILS"]))

        for date in unique_dates:
            date_data = df_filtered[df_filtered["DATE"] == date]

            for base_currency in selected_base_currencies:
                # Add base/base = 1.0 row (ILS/ILS or USD/USD)
                result_rows.append(
                    {
                        "Effective_Date": date,
                        "Base_Currency": base_currency,
                        "Source_Currency": base_currency,
                        "Exchange_Rate": 1.0,
                    }
                )

                for source_currency in all_source_currencies:
                    if source_currency == base_currency:
                        continue

                    if base_currency == "ILS":
                        if source_currency in selected_currencies:
                            source_data = date_data[
                                date_data["SOURCE_CURRENCY"] == source_currency
                            ]
                            if not source_data.empty:
                                rate = source_data["RATE_VS_ILS"].iloc[0]
                                result_rows.append(
                                    {
                                        "Effective_Date": date,
                                        "Base_Currency": "ILS",
                                        "Source_Currency": source_currency,
                                        "Exchange_Rate": rate,
                                    }
                                )

                    elif base_currency == "USD" and "USD" in selected_currencies:
                        usd_rate_row = usd_data[usd_data["DATE"] == date]
                        if not usd_rate_row.empty:
                            usd_rate = usd_rate_row["USD_RATE"].iloc[0]
                            if pd.isna(usd_rate) or usd_rate == 0:
                                continue

                            if source_currency == "ILS":
                                rate = 1.0 / usd_rate
                            elif source_currency in selected_currencies:
                                source_data = date_data[
                                    date_data["SOURCE_CURRENCY"] == source_currency
                                ]
                                if not source_data.empty:
                                    source_rate = source_data["RATE_VS_ILS"].iloc[0]
                                    rate = source_rate / usd_rate
                                else:
                                    continue
                            else:
                                continue

                            result_rows.append(
                                {
                                    "Effective_Date": date,
                                    "Base_Currency": "USD",
                                    "Source_Currency": source_currency,
                                    "Exchange_Rate": rate,
                                }
                            )

        result_df = pd.DataFrame(result_rows)
        if result_df.empty:
            return None, "לא נוצרו רשומות לאחר עיבוד הנתונים"

        # Format the date as DD/MM/YYYY and sort reliably
        parsed_dates = pd.to_datetime(result_df["Effective_Date"])
        result_df["Date_for_sorting"] = parsed_dates
        result_df["Effective_Date"] = parsed_dates.dt.strftime("%d/%m/%Y")
        result_df = result_df.sort_values(
            ["Date_for_sorting", "Base_Currency", "Source_Currency"]
        ).drop("Date_for_sorting", axis=1)

        return result_df, None

    except Exception as e:
        return None, f"שגיאה בעיבוד הנתונים: {str(e)}"


def display_current_rates(df, selected_currencies):
    """
    Display current exchange rates in a nice format
    """
    st.subheader("📊 שערי חליפין נוכחיים")

    try:
        if df.empty:
            st.warning("אין נתונים להצגה")
            return

        parsed_dates = pd.to_datetime(df["Effective_Date"], format="%d/%m/%Y")
        latest_date = parsed_dates.max()
        latest_data = df[parsed_dates == latest_date]
        ils_rates = latest_data[latest_data["Base_Currency"] == "ILS"]

        cols = st.columns(len(selected_currencies))
        for i, currency in enumerate(selected_currencies):
            with cols[i]:
                rate_data = ils_rates[ils_rates["Source_Currency"] == currency]
                if not rate_data.empty:
                    rate = rate_data["Exchange_Rate"].iloc[0]
                    st.metric(
                        label=f"{currency}/ILS",
                        value=f"{rate:.4f}",
                        help=f"שער חליפין עדכני עבור {currency}",
                    )
                else:
                    st.metric(
                        label=f"{currency}/ILS",
                        value="לא זמין",
                        help=f"נתונים לא זמינים עבור {currency}",
                    )
    except Exception as e:
        st.error(f"שגיאה בהצגת השערים הנוכחיים: {str(e)}")


# Main application logic
if not selected_currencies:
    st.warning("⚠️ אנא בחר לפחות מטבע מקור אחד")
elif not selected_base_currencies:
    st.warning("⚠️ אנא בחר לפחות מטבע בסיס אחד")
elif start_date > end_date:
    st.error("❌ תאריך התחלה חייב להיות לפני תאריך הסיום")
else:
    st.info(
        "💡 בחר מטבעות ותאריכים בסרגל הצד, ולאחר מכן לחץ על 'הורד נתונים'"
    )

    if download_button:
        with st.spinner("מוריד נתונים מבנק ישראל..."):
            df_raw, error, debug_info = fetch_exchange_rates(
                selected_currencies,
                start_date,
                end_date,
                include_data_type_filter=include_data_type_filter,
            )

        if show_debug and debug_info:
            with st.expander("מידע טכני (בקשת API)", expanded=bool(error)):
                st.json(debug_info)

        if error:
            st.error(f"❌ {error}")
        elif df_raw is None or df_raw.empty:
            st.error("❌ לא התקבלו נתונים מבנק ישראל")
        else:
            st.success("✅ נתונים הורדו בהצלחה!")

            with st.spinner("מעבד ומסנן נתונים..."):
                df_processed, process_error = process_exchange_data(
                    df_raw, selected_currencies, selected_base_currencies
                )

            if process_error:
                st.error(f"❌ {process_error}")
            elif df_processed is None or df_processed.empty:
                st.warning("⚠️ לא נמצאו נתונים המתאימים לקריטריונים שנבחרו")
            else:
                st.success(f"✅ נמצאו {len(df_processed)} רשומות")

                display_current_rates(df_processed, selected_currencies)

                st.subheader("👀 תצוגה מקדימה של הנתונים")
                st.dataframe(df_processed.head(10), use_container_width=True)

                csv_data = df_processed.to_csv(index=False, encoding="utf-8-sig")
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                currencies_label = "_".join(selected_currencies)
                filename = f"exchange_rates_{currencies_label}_{timestamp}.csv"

                st.download_button(
                    label="📥 הורד קובץ CSV",
                    data=csv_data,
                    file_name=filename,
                    mime="text/csv",
                    use_container_width=True,
                    type="primary",
                )

                st.subheader("📈 סיכום")
                col1, col2, col3 = st.columns(3)

                with col1:
                    st.metric("מספר רשומות", len(df_processed))

                with col2:
                    st.metric("מטבעות נבחרים", len(selected_currencies))

                with col3:
                    try:
                        date_range = pd.to_datetime(
                            df_processed["Effective_Date"],
                            format="%d/%m/%Y",
                            errors="coerce",
                        )
                        days_range = (date_range.max() - date_range.min()).days + 1
                        st.metric("טווח ימים", days_range)
                    except Exception:
                        st.metric("טווח ימים", "לא זמין")

# Footer
st.markdown("---")
st.markdown(
    """
    <div style='text-align: center; color: #666; font-size: 0.8em;'>
    נתונים מתקבלים מבנק ישראל | Bank of Israel Exchange Rates<br>
    © כל הזכויות שמורות ל <a href="https://www.linkedin.com/in/avichay-shani-aa478a34">Avichay Shani</a>, 2025
    </div>
    """,
    unsafe_allow_html=True,
)
