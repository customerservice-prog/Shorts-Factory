import unittest
from clipconvert_core import app as core


class YouTubeAgeCheck(unittest.TestCase):
    def test_age_check_stops_without_client_or_queue_retries(self):
        for reason in ("Sign in to confirm your age. This video may be inappropriate for some users.",
                       "Age-restricted video", "Please verify your age"):
            error=ValueError(reason)
            self.assertFalse(core.youtube_access_challenge(error))
            outcome=core.conversion_error("https://www.youtube.com/watch?v=abcdefghijk",error)
            self.assertEqual(outcome["error_code"],"youtube_age_restricted")
            self.assertNotIn("removed",outcome["error"])
            self.assertFalse(outcome["retryable"])
            self.assertFalse(core.auto_retry_eligible(dict(state="error",video_id="abcdefghijk",**outcome)))

    def test_temporary_challenge_is_separate(self):
        error=ValueError("Sign in to confirm you're not a bot")
        self.assertTrue(core.youtube_access_challenge(error))
        outcome=core.conversion_error("https://www.youtube.com/watch?v=abcdefghijk",error)
        self.assertEqual(outcome["error_code"],"youtube_verification_required")
