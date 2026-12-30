"""API worker for RTE Tempo Calendar."""
from __future__ import annotations

import datetime
import logging
import random
import threading
import traceback
from typing import Callable, NamedTuple

from oauthlib.oauth2 import BackendApplicationClient, TokenExpiredError
from oauthlib.oauth2.rfc6749.errors import InvalidClientError, OAuth2Error
import requests
from requests.auth import HTTPBasicAuth
from requests_oauthlib import OAuth2Session

from homeassistant.core import callback

from .const import (
    API_DATE_FORMAT,
    API_KEY_END,
    API_KEY_ERROR,
    API_KEY_ERROR_DESC,
    API_KEY_RESULTS,
    API_KEY_SIGNALS,
    API_KEY_START,
    API_KEY_TYPE,
    API_KEY_UPDATED,
    API_KEY_VALUE,
    API_KEY_VALUES,
    API_REQ_TIMEOUT,
    API_SIGNAL_ENDPOINT,
    API_TEMPO_ENDPOINT,
    API_TOKEN_ENDPOINT,
    API_VALUE_BLUE,
    API_VALUE_PP,
    CONFIRM_CHECK,
    CONFIRM_HOUR,
    CONFIRM_MIN,
    FRANCE_TZ,
    HOUR_OF_CHANGE,
    PP_CHECK_TIMES,
    PP_DAYS_AHEAD,
    USER_AGENT,
)

_LOGGER = logging.getLogger(__name__)


class TempoDay(NamedTuple):
    """Represents a tempo day."""

    Start: datetime.datetime | datetime.date
    End: datetime.datetime | datetime.date
    Value: str
    Updated: datetime.datetime


class PPDay(NamedTuple):
    """Represents the PP (peak period) signal of a calendar day."""

    Day: datetime.date
    Value: bool
    Updated: datetime.datetime


# https://data.rte-france.com/documents/20182/224298/FR_GU_API_Tempo_Like_Supply_Contract_v01.02.pdf
# https://data.rte-france.com/catalog/-/api/doc/user-guide/Signal/1.0 (Signal v2)


class APIWorker(threading.Thread):
    """API Worker is an autonomous thread querying, parsing an caching the RTE Tempo calendar API in an optimal way."""

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        adjusted_days: bool,
        reauth_trigger: Callable[[], None] | None = None,
    ) -> None:
        """Initialize the API Worker thread.

        reauth_trigger is an optional thread safe callback invoked at most once
        per credentials failure streak, only on credential rejection by the API
        (invalid_client, RFC 6749 section 5.2) when a user action (new
        credentials) is required; it never fires on transient OAuth2 errors.
        """
        # Thread
        self._stopevent = threading.Event()
        # OAuth
        self._auth = HTTPBasicAuth(client_id, client_secret)
        self._oauth = OAuth2Session(
            client=BackendApplicationClient(client_id=client_id)
        )
        # Worker
        self._tempo_days_time: list[TempoDay] = []
        self._tempo_days_date: list[TempoDay] = []
        self.adjusted_days: bool = adjusted_days
        # PP signal: None until fetched (the RTE application may not be
        # subscribed to the Signal API, PP entities stay unavailable then)
        self._pp_days: dict[datetime.date, PPDay] | None = None
        self._pp_consecutive_failures = 0
        self._pp_forbidden = False
        # Credentials the worker was built with: public read-only attributes
        # letting the config entry update listener detect credential changes
        self.client_id: str = client_id
        self.client_secret: str = client_secret
        # Failure tracking for log noise reduction
        self._consecutive_failures = 0
        # Reauth tracking (credentials rejected by the API)
        self._reauth_trigger = reauth_trigger
        self._reauth_triggered = False
        # Init parent thread class
        super().__init__(name="RTE Tempo API Worker")

    def get_calendar_days(self) -> list[TempoDay]:
        """Get the tempo days suited for calendar."""
        if self.adjusted_days:
            return self._tempo_days_time
        return self._tempo_days_date

    def get_adjusted_days(self) -> list[TempoDay]:
        """Get the tempo adjusted days."""
        return self._tempo_days_time

    def get_regular_days(self) -> list[TempoDay]:
        """Get the tempo adjusted days."""
        return self._tempo_days_date

    @property
    def pp_signal_available(self) -> bool:
        """Return True once the PP signal has been fetched."""
        return self._pp_days is not None

    def get_pp_day(self, day: datetime.date) -> PPDay | None:
        """Get the PP signal of a day, None if not signaled yet."""
        if self._pp_days is None:
            return None
        return self._pp_days.get(day)

    def run(self):
        """Execute thread payload."""
        _LOGGER.info("Starting thread")
        # Tempo calendar and PP signal are polled on their own schedules
        next_tempo_call = next_pp_call = datetime.datetime.now(FRANCE_TZ)
        stop = False
        while not stop:
            localized_now = datetime.datetime.now(FRANCE_TZ)
            retry_time = localized_now + datetime.timedelta(minutes=10)
            try:
                # First auth
                if self._oauth.token == {} and not self._get_access_token():
                    # Token fetch failed (already logged): skip API calls for
                    # this cycle (fixed 10 minutes retry)
                    next_tempo_call = max(next_tempo_call, retry_time)
                    next_pp_call = max(next_pp_call, retry_time)
                else:
                    if localized_now >= next_tempo_call:
                        end = self._update_tempo_days(
                            localized_now, start_before_days=364, end_after_days=2
                        )
                        # Wait depending on last result fetched
                        next_tempo_call = localized_now + self._compute_wait_time(
                            localized_now, end
                        )
                    if localized_now >= next_pp_call:
                        if self._update_pp_days(localized_now):
                            next_pp_call = compute_next_pp_call(localized_now)
                        else:
                            next_pp_call = retry_time
            except Exception:  # broad catch on purpose: the worker thread must not die
                # Unexpected error during this cycle: treat as transient and
                # retry the calls that were due
                self._record_failure(
                    "Unexpected error during update cycle:\n%s", traceback.format_exc()
                )
                if next_tempo_call <= localized_now:
                    next_tempo_call = retry_time
                if next_pp_call <= localized_now:
                    next_pp_call = retry_time
            wait_time = min(next_tempo_call, next_pp_call) - datetime.datetime.now(
                FRANCE_TZ
            )
            stop = self._stopevent.wait(max(wait_time.total_seconds(), 1.0))
        # stopping thread
        _LOGGER.info("Thread stopped")

    @callback
    def signalstop(self, event):
        """Activate the stop flag in order to stop the thread from within."""
        _LOGGER.info(
            "Stopping RTE Tempo Calendar API Worker serial thread reader (received %s)",
            event,
        )
        self._stopevent.set()

    def update_options(self, adjusted_days: bool):
        """Setter to update serial reader options."""
        _LOGGER.debug("New adjusted days option value: %s", adjusted_days)
        self.adjusted_days = adjusted_days

    def _record_failure(self, message: str, *args) -> None:
        """Log a TRANSIENT API failure with noise reduction.

        Only use this for transient failures (HTTP 5xx, network errors) that
        heal by themselves on a later retry: the first failure of a streak is
        logged at error level, subsequent ones at debug level only, so a user
        is not alarmed while there is nothing they can do about it.

        Permanent failures (HTTP 4xx, OAuth2 errors) must keep logging at
        error level on every attempt because they require user action.
        """
        self._consecutive_failures += 1
        if self._consecutive_failures == 1:
            _LOGGER.error(message, *args)
        else:
            _LOGGER.debug(message, *args)

    def _record_success(self) -> None:
        """Log API recovery after a streak of transient failures, if any."""
        if self._consecutive_failures > 0:
            _LOGGER.info(
                "API recovered after %d failed attempt(s)", self._consecutive_failures
            )
            self._consecutive_failures = 0
        # API is healthy again: allow a new reauth trigger on a future
        # credentials failure streak
        self._reauth_triggered = False

    def _compute_wait_time(
        self, localized_now: datetime.datetime, data_end: datetime.datetime | None
    ) -> datetime.timedelta:
        if not data_end:
            # something went wrong, retry in 10 minutes
            return datetime.timedelta(minutes=10)
        # else compute appropriate wait time depending on date_end
        localized_today = datetime.datetime.combine(
            localized_now.date(), datetime.time(tzinfo=FRANCE_TZ)
        )
        diff = data_end - localized_today
        _LOGGER.debug(
            "Computing wait time based on data_end(%s) - today(%s) = diff(%s)",
            data_end,
            localized_now,
            diff,
        )
        if diff.days == 2:
            # we have next day color, check if we need to confirm or wait until tomorrow
            ref_confirmation = datetime.datetime(
                year=localized_now.year,
                month=localized_now.month,
                day=localized_now.day,
                hour=CONFIRM_HOUR,
                minute=CONFIRM_MIN,
                tzinfo=localized_now.tzinfo,
            )
            if localized_now > ref_confirmation:
                # we are past the confirmation hour, wait until tomorrow
                tomorrow = localized_now + datetime.timedelta(days=1)
                next_call = datetime.datetime(
                    year=tomorrow.year,
                    month=tomorrow.month,
                    day=tomorrow.day,
                    hour=HOUR_OF_CHANGE,
                    tzinfo=localized_now.tzinfo,
                )
                wait_time = next_call - localized_now
                wait_time = datetime.timedelta(
                    seconds=random.randrange(wait_time.seconds, wait_time.seconds + 900)
                )
                _LOGGER.info(
                    "We got next day color, waiting until tomorrow to get futur next day color (wait time is %s)",
                    wait_time,
                )
            else:
                # we are not past the confirmation hour yet, wait until 2nd confirmation call
                tomorrow = localized_now + datetime.timedelta(days=1)
                next_call = datetime.datetime(
                    year=tomorrow.year,
                    month=tomorrow.month,
                    day=tomorrow.day,
                    hour=CONFIRM_CHECK,
                    tzinfo=localized_now.tzinfo,
                )
                wait_time = next_call - localized_now
                wait_time = datetime.timedelta(
                    seconds=random.randrange(
                        wait_time.seconds - 900, wait_time.seconds + 900
                    )  # +- 15min
                )
                _LOGGER.info(
                    "We got next day color but we it is too early to be sure: waiting until confirmation hour to get futur next day color (wait time is %s)",
                    wait_time,
                )
        elif diff.days == 1:
            # we do not have next day color yet
            if localized_now.hour < 6:
                next_call = datetime.datetime(
                    year=localized_now.year,
                    month=localized_now.month,
                    day=localized_now.day,
                    hour=HOUR_OF_CHANGE,
                    second=1,  # workaround for multiples requests spamming API at 5:59:59... because of imprecise wait time
                    tzinfo=localized_now.tzinfo,
                )
                wait_time = next_call - localized_now
                wait_time = datetime.timedelta(
                    seconds=random.randrange(wait_time.seconds, wait_time.seconds + 900)
                )
                _LOGGER.debug(
                    "We do not have next day color yet, waiting hour of day change at %sh (wait time is %s)",
                    HOUR_OF_CHANGE,
                    wait_time,
                )
            else:
                wait_time = datetime.timedelta(minutes=30)
                wait_time = datetime.timedelta(
                    seconds=random.randrange(
                        int(wait_time.seconds * 5 / 6), int(wait_time.seconds * 7 / 6)
                    )
                )
                _LOGGER.debug(
                    "We do not have next day color yet and hour of change (%sh) is already past, retrying soon (wait time is %s)",
                    HOUR_OF_CHANGE,
                    wait_time,
                )
        else:
            # weird, should not happen
            wait_time = datetime.timedelta(hours=1)
            wait_time = datetime.timedelta(
                seconds=random.randrange(
                    int(wait_time.seconds * 5 / 6), int(wait_time.seconds * 7 / 6)
                )
            )
            _LOGGER.warning(
                "Unexpected delta encountered between today and last result, waiting %s as fallback",
                wait_time,
            )
        # all good
        return wait_time

    def _get_access_token(self) -> bool:
        """Fetch a new OAuth2 access token, return True on success.

        Network failures are transient and silenced after the first occurrence
        (via _record_failure); OAuth2 errors (bad credentials) are permanent
        and always logged at error level.
        """
        _LOGGER.debug("Requesting access token")
        try:
            headers = {
                "User-Agent": USER_AGENT,
            }
            self._oauth.fetch_token(token_url=API_TOKEN_ENDPOINT, auth=self._auth, headers=headers)
        except requests.exceptions.RequestException as requests_exception:
            # Transient: network-level failure, heals on retry
            self._record_failure("Fetching OAuth2 access token failed: %s", requests_exception)
            return False
        except OAuth2Error as oauth_exception:
            # Always log as error (issue #75 semantics for OAuth2 errors)
            _LOGGER.error("Fetching OAuth2 access token failed: %s", oauth_exception)
            # The credentials are rejected by the API (invalid_client, RFC 6749
            # section 5.2): request a Home Assistant reauth flow so the user can
            # provide new ones (only once per failure streak: the flag is reset
            # when the API recovers). Transient OAuth2 errors (e.g. server
            # errors) are only logged above, never triggering reauth.
            if (
                isinstance(oauth_exception, InvalidClientError)
                and not self._reauth_triggered
                and self._reauth_trigger is not None
            ):
                self._reauth_triggered = True
                self._reauth_trigger()
            return False
        return True

    def _get_api_data(
        self, endpoint: str, start: datetime.datetime, end: datetime.datetime
    ) -> requests.Response:
        # prepare params
        start_str = start.strftime(API_DATE_FORMAT)
        end_str = end.strftime(API_DATE_FORMAT)
        params = {
            "start_date": start_str[:-2] + ":" + start_str[-2:],
            "end_date": end_str[:-2] + ":" + end_str[-2:],
        }
        headers = {
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        _LOGGER.debug(
            "Calling %s with start_date as '%s' and end_date as '%s'",
            endpoint,
            start_str,
            end_str,
        )
        # fetch data
        try:
            return self._oauth.get(
                endpoint,
                params=params,
                timeout=API_REQ_TIMEOUT,
                headers=headers,
            )
        except TokenExpiredError:
            self._get_access_token()
            return self._oauth.get(
                endpoint,
                params=params,
                timeout=API_REQ_TIMEOUT,
                headers=headers,
            )

    def _update_tempo_days(
        self, reftime: datetime.datetime, start_before_days: int, end_after_days: int
    ) -> datetime.datetime | None:
        # nullify time but keep date and tz
        localized_date = datetime.datetime.combine(
            reftime.date(), datetime.time(tzinfo=FRANCE_TZ)
        )
        # Get maximum calendar range from current time
        start = localized_date - datetime.timedelta(days=start_before_days)
        end = localized_date + datetime.timedelta(days=end_after_days)
        # Get data
        try:
            response = self._get_api_data(API_TEMPO_ENDPOINT, start, end)
            handle_api_errors(response)
        except requests.exceptions.RequestException as requests_exception:
            # Transient: network-level failure, heals on retry
            self._record_failure("API request failed: %s", requests_exception)
            return None
        except OAuth2Error as oauth_execption:
            # Permanent: requires user action (credentials), always log as error
            _LOGGER.error("API request failed with OAuth2 error: %s", oauth_execption)
            return None
        except ServerError as http_error:
            # Transient: server-side 5xx errors, may heal on retry
            self._record_failure(
                "API request failed with HTTP error code: %s", http_error
            )
            return None
        except (BadRequest, UnexpectedError) as http_error:
            # Permanent/actionable: HTTP 4xx and undocumented codes, always log as error
            _LOGGER.error("API request failed with HTTP error code: %s", http_error)
            return None
        try:
            payload = response.json()
        except requests.JSONDecodeError as exc:
            _LOGGER.error(
                "JSON parsing error on a HTTP 200 request (%s):\n%s", exc, response.text
            )
            return None
        try:
            raw_tempo_days = payload[API_KEY_RESULTS][API_KEY_VALUES]
        except (KeyError, TypeError) as unexpected_payload:
            # Unexpected payload shape on a HTTP 200: treat as transient/recoverable
            self._record_failure(
                "Unexpected API payload structure (%s): %s",
                unexpected_payload,
                response.text,
            )
            return None
        # Parse datetimes and fix time for start and end dates
        tempo_days_time: list[TempoDay] = []
        time_days_date: list[TempoDay] = []
        for tempo_day in raw_tempo_days:
            try:
                tempo_days_time.append(
                    TempoDay(
                        Start=adjust_tempo_time(
                            parse_rte_api_datetime(tempo_day[API_KEY_START])
                        ),
                        End=adjust_tempo_time(
                            parse_rte_api_datetime(tempo_day[API_KEY_END])
                        ),
                        Value=tempo_day[API_KEY_VALUE],
                        Updated=parse_rte_api_datetime(tempo_day[API_KEY_UPDATED]),
                    )
                )
                time_days_date.append(
                    TempoDay(
                        Start=parse_rte_api_date(tempo_day[API_KEY_START]),
                        End=parse_rte_api_date(tempo_day[API_KEY_END]),
                        Value=tempo_day[API_KEY_VALUE],
                        Updated=parse_rte_api_datetime(tempo_day[API_KEY_UPDATED]),
                    )
                )
            except KeyError as key_error:
                if tempo_day.get(API_KEY_START) == "2022-12-28T00:00:00+01:00":
                    # RTE has issued a warning concerning this day missing data on their API: its blue
                    tempo_days_time.append(
                        TempoDay(
                            Start=adjust_tempo_time(
                                parse_rte_api_datetime(tempo_day[API_KEY_START])
                            ),
                            End=adjust_tempo_time(
                                parse_rte_api_datetime(tempo_day[API_KEY_END])
                            ),
                            Value=API_VALUE_BLUE,
                            Updated=parse_rte_api_datetime(tempo_day[API_KEY_UPDATED]),
                        )
                    )
                    time_days_date.append(
                        TempoDay(
                            Start=parse_rte_api_date(tempo_day[API_KEY_START]),
                            End=parse_rte_api_date(tempo_day[API_KEY_END]),
                            Value=API_VALUE_BLUE,
                            Updated=parse_rte_api_datetime(tempo_day[API_KEY_UPDATED]),
                        )
                    )
                else:
                    _LOGGER.warning(
                        "Following day failed to be processed with %s, skipping: %s",
                        repr(key_error),
                        tempo_day,
                    )
        # Record successful fetch (resets transient failure streak)
        self._record_success()
        # Save data in memory
        self._tempo_days_time = tempo_days_time
        self._tempo_days_date = time_days_date
        # Return results last end date in order for caller to compute next call time
        if len(self._tempo_days_date) > 0:
            newest_result = self._tempo_days_date[0].End
            return datetime.datetime(
                year=newest_result.year,
                month=newest_result.month,
                day=newest_result.day,
                tzinfo=FRANCE_TZ,
            )
        return None

    def _record_pp_failure(self, message: str, *args) -> None:
        """Log a transient PP signal failure: warning once per streak, then debug.

        The PP signal is optional, its failures never raise errors and do not
        interfere with the Tempo failure streak.
        """
        self._pp_consecutive_failures += 1
        if self._pp_consecutive_failures == 1:
            _LOGGER.warning(message, *args)
        else:
            _LOGGER.debug(message, *args)

    def _update_pp_days(self, reftime: datetime.datetime) -> bool:
        """Fetch the PP signal of the next days.

        Return False on a transient failure (retry soon), True otherwise.
        """
        # nullify time but keep date and tz
        start = datetime.datetime.combine(
            reftime.date(), datetime.time(tzinfo=FRANCE_TZ)
        )
        end = start + datetime.timedelta(days=PP_DAYS_AHEAD)
        try:
            response = self._get_api_data(API_SIGNAL_ENDPOINT, start, end)
            handle_api_errors(response)
        except (
            requests.exceptions.RequestException,
            ServerError,
            OAuth2Error,  # e.g. failed token renewal, already logged
        ) as transient_error:
            self._record_pp_failure("PP signal request failed: %s", transient_error)
            return False
        except BadRequest as http_error:
            if http_error.code == 403:
                # The RTE application is not subscribed to the Signal API
                # (optional feature): tell it once until the signal is available
                log = _LOGGER.debug if self._pp_forbidden else _LOGGER.info
                log(
                    "PP signal unavailable (HTTP 403): subscribe your RTE application "
                    "to the 'Signal' API to get the PP sensors"
                )
                self._pp_forbidden = True
                self._pp_days = None
                return True
            _LOGGER.error("PP signal request failed with HTTP error code: %s", http_error)
            return True
        except UnexpectedError as permanent_error:
            _LOGGER.error("PP signal request failed: %s", permanent_error)
            return True
        try:
            pp_days: dict[datetime.date, PPDay] = {}
            for signal in response.json()[API_KEY_SIGNALS]:
                if signal[API_KEY_TYPE] != API_VALUE_PP:
                    continue
                for value in signal[API_KEY_VALUES]:
                    day = parse_rte_api_date(value[API_KEY_START])
                    pp_days[day] = PPDay(
                        Day=day,
                        Value=bool(value[API_KEY_VALUE]),
                        Updated=parse_rte_api_datetime(value[API_KEY_UPDATED]),
                    )
        except (requests.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            self._record_pp_failure(
                "Unexpected PP signal payload (%s): %s", repr(exc), response.text
            )
            return False
        if self._pp_consecutive_failures > 0 or self._pp_forbidden:
            _LOGGER.info("PP signal available again")
            self._pp_consecutive_failures = 0
            self._pp_forbidden = False
        self._pp_days = pp_days
        return True


def compute_next_pp_call(localized_now: datetime.datetime) -> datetime.datetime:
    """Return the next PP signal check time (with up to 5 minutes of jitter)."""
    for hour, minute in PP_CHECK_TIMES:
        next_call = localized_now.replace(
            hour=hour, minute=minute, second=0, microsecond=0
        )
        if next_call > localized_now:
            break
    else:
        hour, minute = PP_CHECK_TIMES[0]
        next_call = (localized_now + datetime.timedelta(days=1)).replace(
            hour=hour, minute=minute, second=0, microsecond=0
        )
    return next_call + datetime.timedelta(seconds=random.randrange(300))


def adjust_tempo_time(date: datetime.datetime) -> datetime.datetime:
    """RTE API give midnight to midnight date time while it actually goes from 6 to 6 AM."""
    return date + datetime.timedelta(hours=HOUR_OF_CHANGE)


def parse_rte_api_datetime(date: str) -> datetime.datetime:
    """RTE API has a date format incompatible with python parsing."""
    date = (
        date[:-3] + date[-2:]
    )  # switch to a python format (remove ':' from rte tzinfo)
    return datetime.datetime.strptime(date, API_DATE_FORMAT)


def parse_rte_api_date(date: str) -> datetime.date:
    """RTE API has a date format incompatible with python parsing."""
    day_datetime = parse_rte_api_datetime(date)
    return datetime.date(
        year=day_datetime.year, month=day_datetime.month, day=day_datetime.day
    )


def application_tester(client_id: str, client_secret: str):
    """Test application credentials against the API."""
    auth = HTTPBasicAuth(client_id, client_secret)
    oauth = OAuth2Session(client=BackendApplicationClient(client_id=client_id))
    oauth.fetch_token(token_url=API_TOKEN_ENDPOINT, auth=auth)
    response = oauth.get(API_TEMPO_ENDPOINT, timeout=API_REQ_TIMEOUT)
    handle_api_errors(response)


def handle_api_errors(response: requests.Response):
    """Use to handle all errors described in the API documentation."""
    if response.status_code == 400:
        try:
            payload = response.json()
            raise BadRequest(
                response.status_code,
                f"{payload[API_KEY_ERROR]}: {payload[API_KEY_ERROR_DESC]}",
            )
        except requests.JSONDecodeError as exc:
            raise BadRequest(
                response.status_code, f"Failed to decode JSON payload: {response.text}"
            ) from exc
        except KeyError as exc:
            raise BadRequest(
                response.status_code,
                f"Failed to decode access JSON error payload: {response.text}",
            ) from exc
    elif response.status_code == 401:
        raise BadRequest(response.status_code, "Unauthorized")
    elif response.status_code == 403:
        raise BadRequest(response.status_code, "Forbidden")
    elif response.status_code == 404:
        raise BadRequest(response.status_code, "Not Found")
    elif response.status_code == 408:
        # Transient by nature (request timeout), retried on the fixed schedule
        raise ServerError(response.status_code, "Request Time-out")
    elif response.status_code == 413:
        raise BadRequest(response.status_code, "Request Entity Too Large")
    elif response.status_code == 414:
        raise BadRequest(response.status_code, "Request-URI Too Long")
    elif response.status_code == 429:
        # Transient by nature (rate limiting/backoff), retried on the fixed schedule
        raise ServerError(response.status_code, "Too Many Requests")
    elif 500 <= response.status_code < 600:
        # Any server-side error is transient: try to decode the JSON error
        # payload for a meaningful message, fallback on the raw response text
        try:
            payload = response.json()
            raise ServerError(
                response.status_code,
                f"{payload[API_KEY_ERROR]}: {payload[API_KEY_ERROR_DESC]}",
            )
        except requests.JSONDecodeError as exc:
            raise ServerError(
                response.status_code, f"Failed to decode JSON payload: {response.text}"
            ) from exc
        except KeyError as exc:
            raise ServerError(
                response.status_code,
                f"Failed to decode access JSON error payload: {response.text}",
            ) from exc
    elif response.status_code != 200:
        raise UnexpectedError(
            response.status_code, f"Unexpected HTTP code: {response.text}"
        )


class BadRequest(Exception):
    """Represents a permanent API HTTP 4xx error."""

    def __init__(self, code: int, message: str) -> None:
        """Initialize the BadRequest exception."""
        self.code = code
        super().__init__(f"HTTP code {code}: {message}")


class ServerError(Exception):
    """Represents a transient API error (HTTP 5xx, or 408/429)."""

    def __init__(self, code: int, message: str) -> None:
        """Initialize the ServerError exception."""
        self.code = code
        super().__init__(f"HTTP code {code}: {message}")


class UnexpectedError(Exception):
    """Represents any HTTP error not described by the API documentation."""

    def __init__(self, code: int, message: str) -> None:
        """Initialize the UnexpectedError exception."""
        self.code = code
        super().__init__(f"HTTP code {code}: {message}")
