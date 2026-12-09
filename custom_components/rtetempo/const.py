"""Constants for the RTE Tempo Calendar integration."""
from zoneinfo import ZoneInfo

DOMAIN = "rtetempo"


# Config Flow

CONFIG_CLIENT_ID = "client_id"
CONFIG_CLIEND_SECRET = "client_secret"
OPTION_ADJUSTED_DAYS = "adjusted_days"
# Injected into config flow descriptions as a placeholder because hassfest
# forbids raw URLs in translation strings
RTE_APPS_URL = "https://data.rte-france.com/group/guest/apps"


# Service Device

DEVICE_NAME = "RTE Tempo"
DEVICE_MANUFACTURER = "RTE"
DEVICE_MODEL = "Calendrier Tempo"


# Sensors

SENSOR_COLOR_BLUE_NAME = "Bleu"
SENSOR_COLOR_BLUE_EMOJI = "🔵"
SENSOR_COLOR_WHITE_NAME = "Blanc"
SENSOR_COLOR_WHITE_EMOJI = "⚪"
SENSOR_COLOR_RED_NAME = "Ro" + "uge"  # codespell workaround
SENSOR_COLOR_RED_EMOJI = "🔴"
SENSOR_COLOR_UNKNOWN_NAME = "inconnu"
SENSOR_COLOR_UNKNOWN_EMOJI = "❓"


# API

FRANCE_TZ = ZoneInfo("Europe/Paris")
API_DOMAIN = "digital.iservices.rte-france.com"
API_TOKEN_ENDPOINT = f"https://{API_DOMAIN}/token/oauth"
API_TEMPO_ENDPOINT = (
    f"https://{API_DOMAIN}/open_api/tempo_like_supply_contract/v1/tempo_like_calendars"
)
API_SIGNAL_ENDPOINT = f"https://{API_DOMAIN}/open_api/signal/v2/signals"
API_REQ_TIMEOUT = 3
API_DATE_FORMAT = "%Y-%m-%dT%H:%M:%S%z"
API_KEY_ERROR = "error"
API_KEY_ERROR_DESC = "error_description"
API_KEY_RESULTS = "tempo_like_calendars"
API_KEY_VALUES = "values"
API_KEY_START = "start_date"
API_KEY_END = "end_date"
API_KEY_VALUE = "value"
API_KEY_UPDATED = "updated_date"
API_VALUE_RED = "RED"
API_VALUE_WHITE = "WHITE"
API_VALUE_BLUE = "BLUE"
API_KEY_SIGNALS = "signals"
API_KEY_TYPE = "type"
API_VALUE_PP = "PP"
API_ATTRIBUTION = "Données fournies par data.rte-france.com"
USER_AGENT = "github.com/hekmon/rtetempo v1.6.0-beta1"


# Tempo def

HOUR_OF_CHANGE = 6
OFF_PEAK_START = 22
TOTAL_RED_DAYS = 22
TOTAL_WHITE_DAYS = 43
CYCLE_START_MONTH = 9
CYCLE_START_DAY = 1
CONFIRM_HOUR = 10
CONFIRM_MIN = 40
CONFIRM_CHECK = 11

# Red days monthly tunnel (CRE deliberation n°2026-189 of 2026-10-21, figure 1)
# Since 2026-11-01, red days are selected with the capacity mechanism peak day (PP)
# method: the cumulative number of red days at the end of each month must stay
# within [min, max]. The guide curve is the target RTE aims for (not a bound).
# https://www.cre.fr/fileadmin/Documents/Deliberations/2026/261021_2026-189_algorithme_de_tirage_jours_Tempo.pdf
RED_DAYS_TUNNEL_START_YEAR = 2026  # first cycle (2026-2027) using the tunnel
RED_DAYS_TUNNEL = {
    # month: (cumulative min, guide curve, cumulative max) at end of month
    11: (0, 1, 3),
    12: (6, 6, 6),
    1: (13, 16, 19),
    2: (20, 21, 22),
    3: (22, 22, 22),
}
# Days that can never be red (in addition to week-ends and national holidays)
RED_DAYS_EXCLUDED = ((12, 24), (12, 31))  # (month, day)


# PP (peak period) signal def
#   Since November 2026 Tempo red days are PP days. RTE signals a PP day at
#   D-2 12:00 or D-1 9:30, a non PP day at D-1 19:00 (exceptionally a PP day
#   from D-3 19:00): poll a few minutes after each publication time.

PP_CHECK_TIMES = ((9, 45), (12, 15), (19, 15))
PP_DAYS_AHEAD = 4
