# moisam-campaigns

모이삼 실시간 체험단 모집 공고를 자동으로 수집해 `campaigns_live.json`으로 제공하는 저장소입니다.
`collect_campaigns.py`가 네이버 블로그 RSS 20곳에서 최근 14일간의 모집 공고를 모아 JSON으로 저장합니다.
GitHub Actions로 하루 4회(한국시간 03:00, 09:00, 15:00, 21:00) 자동 갱신됩니다.
