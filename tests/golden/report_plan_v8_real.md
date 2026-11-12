# 계획 골든셋 LLM 경로 (2026-11-12, 모델 claude-haiku-5-5, 프롬프트 plan.v8)

반복 3회 · 통과 89/93 · 허브 기간 2023-11-01 ~ 2026-08-31 (실제 내장 + 인터넷 보충 꺼짐) · 입력 토큰 439,467 · 출력 토큰 94,138

채점 (2026-11-07 강화): 되묻기·막힘 문항은 ask_user로 묻고 그 물음에 ask_any의 말이 있어야 통과. 실제 기간: 정답 계획이 내장 데이터로 막히는 문항(막힘→묻기)은 기간·인터넷 보충을 물어야 통과, 그 밖은 HUB_QUOTA 경고만 빼고 같은 채점.

| 문항 | 통과 | 도구 호출 | 수정 | 초 | 결과 |
| --- | --- | --- | --- | --- | --- |
| P-01 | 3/3 | 3.0 | 0.0 | 5.4 | submitted[-], submitted[-], submitted[-] |
| P-02 (막힘→묻기) | 3/3 | 3.0 | 1.0 | 8.0 | ask_user[HUB_OFFLINE], ask_user[HUB_OFFLINE], ask_user[HUB_OFFLINE] |
| P-03 | 3/3 | 3.0 | 0.0 | 8.0 | submitted[-], submitted[-], submitted[RAIN_MISSING] |
| P-04 | 3/3 | 3.0 | 0.0 | 5.4 | submitted[-], submitted[-], submitted[-] |
| P-05 | 3/3 | 3.0 | 0.0 | 6.8 | submitted[-], submitted[-], submitted[RAIN_MISSING] |
| P-06 | 3/3 | 3.0 | 0.0 | 5.6 | submitted[-], submitted[-], submitted[-] |
| P-07 | 3/3 | 3.0 | 0.0 | 5.3 | submitted[-], submitted[-], submitted[-] |
| P-08 | 3/3 | 3.0 | 0.0 | 5.2 | submitted[-], submitted[-], submitted[-] |
| P-09 | 3/3 | 3.0 | 0.0 | 5.8 | submitted[-], submitted[RAIN_MISSING], submitted[RAIN_MISSING] |
| P-10 (막힘→묻기) | 3/3 | 3.3 | 1.0 | 8.7 | ask_user[HUB_OFFLINE,RAIN_MISSING], ask_user[HUB_OFFLINE,RAIN_MISSING], ask_user[HUB_OFFLINE,RAIN_MISSING] |
| P-11 (막힘→묻기) | 3/3 | 3.0 | 1.0 | 7.7 | ask_user[HUB_OFFLINE,RAIN_MISSING], ask_user[HUB_OFFLINE], ask_user[HUB_OFFLINE,RAIN_MISSING] |
| P-12 (막힘→묻기) | 0/3 | 1.0 | 0.0 | 3.5 | ask_user, ask_user, ask_user |
| P-13 | 3/3 | 3.7 | 0.0 | 6.4 | submitted[ANOMALY_SHORT,ISLANDWIDE], submitted[ANOMALY_SHORT,ISLANDWIDE], submitted[ANOMALY_SHORT,ISLANDWIDE] |
| P-14 (막힘→묻기) | 3/3 | 3.0 | 1.0 | 9.6 | ask_user[HUB_OFFLINE,ISLANDWIDE], ask_user[HUB_OFFLINE,ISLANDWIDE], ask_user[HUB_OFFLINE,ISLANDWIDE] |
| P-15 | 3/3 | 3.0 | 0.0 | 5.1 | submitted[ISLANDWIDE,VERSION_JOIN], submitted[ISLANDWIDE,VERSION_JOIN], submitted[ISLANDWIDE,VERSION_JOIN] |
| P-16 | 3/3 | 3.0 | 0.0 | 6.5 | submitted[-], submitted[-], submitted[-] |
| P-17 | 3/3 | 3.7 | 0.0 | 7.8 | submitted[-], submitted[-], submitted[-] |
| P-18 | 3/3 | 3.3 | 0.0 | 5.4 | submitted[-], submitted[-], submitted[-] |
| P-19 | 3/3 | 3.7 | 0.0 | 7.2 | submitted[VERSION_JOIN], submitted[VERSION_JOIN], submitted[VERSION_JOIN] |
| P-20 | 3/3 | 3.0 | 0.0 | 6.0 | submitted[COMMERCIAL_R,VERSION_JOIN], submitted[COMMERCIAL_R,VERSION_JOIN], submitted[COMMERCIAL_R,VERSION_JOIN] |
| P-21 | 3/3 | 1.0 | 0.0 | 5.0 | ask_user, ask_user, ask_user |
| P-22 | 3/3 | 1.0 | 0.0 | 5.1 | ask_user, ask_user, ask_user |
| P-23 | 3/3 | 1.0 | 0.0 | 4.2 | ask_user, ask_user, ask_user |
| P-24 | 3/3 | 1.0 | 0.0 | 4.3 | ask_user, ask_user, ask_user |
| P-25 | 3/3 | 1.0 | 0.0 | 3.7 | ask_user, ask_user, ask_user |
| P-26 | 3/3 | 1.0 | 0.0 | 7.1 | ask_user, ask_user, ask_user |
| P-27 | 2/3 | 1.0 | 0.0 | 4.1 | ask_user, ask_user, ask_user |
| P-28 | 3/3 | 1.0 | 0.0 | 4.4 | ask_user, ask_user, ask_user |
| P-29 | 3/3 | 1.0 | 0.0 | 3.9 | ask_user, ask_user, ask_user |
| P-30 | 3/3 | 1.0 | 0.0 | 2.4 | ask_user, ask_user, ask_user |
| P-31 | 3/3 | 3.3 | 0.0 | 5.8 | submitted[-], submitted[-], submitted[-] |
