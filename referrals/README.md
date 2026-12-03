# Referral sharer

Posts your referral codes to places that welcome them, and keeps you inside each place's rules.

- **Reddit** (subreddits listed in `venues.json`): posts automatically through Reddit's official API.
- **referralcodes.com, Refermate, etc.**: these have no API, so the tool prints a ready-to-paste listing for each code and opens their pages for you.

## Setup

1. `pip install -r requirements.txt`
2. `cp codes.example.json codes.json` and fill in your codes. `codes.json` is git-ignored.
3. Create a Reddit "script" app at https://www.reddit.com/prefs/apps, then set:
   ```
   export REDDIT_CLIENT_ID=...
   export REDDIT_CLIENT_SECRET=...
   export REDDIT_USERNAME=...
   export REDDIT_PASSWORD=...
   ```
4. For each subreddit in `venues.json`, read its rules and adjust `title_format`, `flair_text` and `cooldown_days` to match. Then set `rules_checked` to `true`. Nothing is posted to a subreddit until you do this.

## Use

```
python referrals.py list          # your codes and when each was last posted
python referrals.py plan          # dry run: exactly what would be posted, and what's skipped and why
python referrals.py post          # post, asking before each one
python referrals.py post --yes    # post without asking (e.g. from cron)
python referrals.py manual --open # listings for the non-API sites
```

Running `post` on a schedule (for example, weekly via cron) is safe: the cooldowns in `venues.json` and the history in `state.json` prevent reposting the same program to the same subreddit too often.

## Rails you shouldn't remove

Each post discloses that it's your referral. The tool also enforces per-subreddit cooldowns, a gap between posts, a cap on posts per run, and skips expired codes. Subreddits and referral programs ban accounts that repost often or post without disclosure, and many programs take back bonuses earned that way. Also check your own referral programs' terms: a few don't allow public posting at all.
