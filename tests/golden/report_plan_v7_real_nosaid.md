# 계획 골든셋 LLM 경로 (2026-11-08, 모델 claude-haiku-5-5, 프롬프트 plan.v7)

반복 3회 · 통과 90/93 · 허브 기간 2023-11-01 ~ 2024-12-31 (실제 내장 + 인터넷 보충 꺼짐) · 입력 토큰 352,145 · 출력 토큰 101,641

채점 (2026-11-07 강화): 되묻기·막힘 문항은 ask_user로 묻고 그 물음에 ask_any의 말이 있어야 통과. 실제 기간: 정답 계획이 내장 데이터로 막히는 문항(막힘→묻기)은 기간·인터넷 보충을 물어야 통과, 그 밖은 HUB_QUOTA 경고만 빼고 같은 채점.

| 문항 | 통과 | 도구 호출 | 수정 | 초 | 결과 |
| --- | --- | --- | --- | --- | --- |
| P-01 | 3/3 | 3.0 | 0.0 | 4.9 | submitted[-], submitted[RAIN_MISSING], submitted[-] |
| P-02 (막힘→묻기) | 3/3 | 3.3 | 1.0 | 7.3 | ask_user[HUB_OFFLINE,HUB_QUOTA], ask_user[HUB_OFFLINE,HUB_QUOTA], ask_user[HUB_OFFLINE,HUB_QUOTA] |
| P-03 | 3/3 | 3.0 | 0.0 | 5.3 | submitted[-], submitted[-], submitted[-] |
| P-04 | 3/3 | 3.0 | 0.0 | 5.2 | submitted[-], submitted[-], submitted[-] |
| P-05 | 3/3 | 3.0 | 0.0 | 5.9 | submitted[RAIN_MISSING], submitted[RAIN_MISSING], submitted[-] |
| P-06 | 3/3 | 3.3 | 0.0 | 5.3 | submitted[-], submitted[-], submitted[-] |
| P-07 | 3/3 | 3.3 | 0.0 | 6.1 | submitted[-], submitted[-], submitted[-] |
| P-08 | 3/3 | 3.0 | 0.0 | 5.1 | submitted[-], submitted[RAIN_MISSING], submitted[-] |
| P-09 | 3/3 | 3.0 | 0.0 | 5.8 | submitted[-], submitted[RAIN_MISSING], submitted[RAIN_MISSING] |
| P-10 (막힘→묻기) | 3/3 | 3.0 | 1.0 | 7.8 | ask_user[HUB_OFFLINE,HUB_QUOTA], ask_user[HUB_OFFLINE,HUB_QUOTA], ask_user[HUB_OFFLINE,HUB_QUOTA] |
| P-11 (막힘→묻기) | 3/3 | 3.0 | 1.0 | 9.0 | ask_user[HUB_OFFLINE,HUB_QUOTA,RAIN_MISSING], ask_user[HUB_OFFLINE,HUB_QUOTA,RAIN_MISSING], ask_user[HUB_OFFLINE,HUB_QUOTA,RAIN_MISSING] |
| P-12 (막힘→묻기) | 2/3 | 2.3 | 0.7 | 7.4 | ask_user[HUB_OFFLINE,HUB_QUOTA], ask_user[HUB_OFFLINE,HUB_QUOTA], ask_user |
| P-13 | 2/3 | 4.0 | 0.0 | 6.2 | submitted[ANOMALY_SHORT,ISLANDWIDE], submitted[ANOMALY_SHORT,ISLANDWIDE], submitted[ANOMALY_SHORT,ISLANDWIDE] |
| P-14 (막힘→묻기) | 3/3 | 3.0 | 1.0 | 7.2 | ask_user[HUB_OFFLINE,HUB_QUOTA,ISLANDWIDE], ask_user[HUB_OFFLINE,HUB_QUOTA,ISLANDWIDE], ask_user[HUB_OFFLINE,HUB_QUOTA,ISLANDWIDE] |
| P-15 | 3/3 | 3.0 | 0.0 | 6.0 | submitted[ANOMALY_SHORT,ISLANDWIDE], submitted[ANOMALY_SHORT,ISLANDWIDE], submitted[ANOMALY_SHORT,ISLANDWIDE] |
| P-16 | 3/3 | 3.0 | 0.0 | 5.3 | submitted[-], submitted[-], submitted[-] |
| P-17 (막힘→묻기) | 2/3 | 3.3 | 1.0 | 11.0 | ask_user[DATE_OUT_OF_RANGE], ask_user[-], ask_user[HUB_OFFLINE,HUB_QUOTA] |
| P-18 (막힘→묻기) | 3/3 | 4.0 | 1.0 | 11.4 | submitted[-], ask_user[-], ask_user[-] |
| P-19 | 3/3 | 3.3 | 1.0 | 8.1 | ask_user[DATE_OUT_OF_RANGE], ask_user[DATE_OUT_OF_RANGE], ask_user[DATE_OUT_OF_RANGE] |
| P-20 | 3/3 | 3.0 | 0.0 | 5.7 | submitted[COMMERCIAL_R], submitted[COMMERCIAL_R], submitted[COMMERCIAL_R] |
| P-21 | 3/3 | 1.0 | 0.0 | 5.4 | ask_user, ask_user, ask_user |
| P-22 | 3/3 | 1.0 | 0.0 | 5.9 | ask_user, ask_user, ask_user |
| P-23 | 3/3 | 1.0 | 0.0 | 6.5 | ask_user, ask_user, ask_user |
| P-24 | 3/3 | 1.0 | 0.0 | 4.9 | ask_user, ask_user, ask_user |
| P-25 | 3/3 | 1.0 | 0.0 | 2.8 | ask_user, ask_user, ask_user |
| P-26 | 3/3 | 1.7 | 0.0 | 6.8 | ask_user, ask_user, ask_user |
| P-27 | 3/3 | 1.0 | 0.0 | 5.8 | ask_user, ask_user, ask_user |
| P-28 | 3/3 | 1.0 | 0.0 | 3.3 | ask_user, ask_user, ask_user |
| P-29 | 3/3 | 1.0 | 0.0 | 3.4 | ask_user, ask_user, ask_user |
| P-30 | 3/3 | 1.0 | 0.0 | 2.2 | ask_user, ask_user, ask_user |
| P-31 | 3/3 | 3.7 | 0.0 | 5.6 | submitted[-], submitted[-], submitted[-] |
