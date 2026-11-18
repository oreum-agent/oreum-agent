# 계획 골든셋 LLM 경로 (2026-11-18, 모델 claude-haiku-5-5, 프롬프트 plan.v10)

반복 3회 · 통과 118/120 · 허브 기간 2019-01-01 ~ 2026-08-31 (실제 내장 + 인터넷 보충 꺼짐) · 입력 토큰 738,775 · 출력 토큰 112,341

채점 (2026-11-07 강화): 되묻기·막힘 문항은 ask_user로 묻고 그 물음에 ask_any의 말이 있어야 통과. 실제 기간: 정답 계획이 내장 데이터로 막히는 문항(막힘→묻기)은 기간·인터넷 보충을 물어야 통과, 그 밖은 HUB_QUOTA 경고만 빼고 같은 채점.

| 문항 | 통과 | 도구 호출 | 수정 | 초 | 결과 |
| --- | --- | --- | --- | --- | --- |
| P-01 | 3/3 | 3.0 | 0.0 | 5.1 | submitted[-], submitted[-], submitted[-] |
| P-02 | 3/3 | 3.0 | 0.0 | 4.9 | submitted[-], submitted[-], submitted[-] |
| P-03 | 3/3 | 3.0 | 0.0 | 5.1 | submitted[-], submitted[-], submitted[-] |
| P-04 | 3/3 | 3.0 | 0.0 | 5.7 | submitted[-], submitted[-], submitted[-] |
| P-05 | 3/3 | 3.0 | 0.0 | 5.1 | submitted[-], submitted[-], submitted[-] |
| P-06 | 3/3 | 3.0 | 0.0 | 4.8 | submitted[-], submitted[-], submitted[-] |
| P-07 | 3/3 | 3.0 | 0.0 | 5.0 | submitted[-], submitted[-], submitted[-] |
| P-08 | 3/3 | 3.0 | 0.0 | 4.8 | submitted[-], submitted[-], submitted[-] |
| P-09 | 3/3 | 3.0 | 0.0 | 5.1 | submitted[-], submitted[-], submitted[-] |
| P-10 | 3/3 | 3.3 | 0.0 | 5.8 | submitted[-], submitted[-], submitted[-] |
| P-11 | 3/3 | 3.0 | 0.0 | 5.1 | submitted[-], submitted[-], submitted[-] |
| P-12 | 3/3 | 3.0 | 0.0 | 5.6 | submitted[-], submitted[-], submitted[-] |
| P-13 | 3/3 | 3.7 | 0.0 | 5.5 | submitted[ANOMALY_SHORT,ISLANDWIDE], submitted[ANOMALY_SHORT,ISLANDWIDE], submitted[ANOMALY_SHORT,ISLANDWIDE] |
| P-14 | 3/3 | 3.0 | 0.0 | 5.4 | submitted[ISLANDWIDE], submitted[ISLANDWIDE], submitted[ISLANDWIDE] |
| P-15 | 3/3 | 3.0 | 0.0 | 4.9 | submitted[ISLANDWIDE,VERSION_JOIN], submitted[ISLANDWIDE,VERSION_JOIN], submitted[ISLANDWIDE,VERSION_JOIN] |
| P-16 | 3/3 | 3.0 | 0.0 | 4.9 | submitted[-], submitted[-], submitted[-] |
| P-17 | 3/3 | 3.3 | 0.0 | 6.1 | submitted[-], submitted[-], submitted[-] |
| P-18 | 3/3 | 3.0 | 0.0 | 5.0 | submitted[-], submitted[-], submitted[-] |
| P-19 | 3/3 | 3.0 | 0.0 | 6.1 | submitted[VERSION_JOIN], submitted[VERSION_JOIN], submitted[VERSION_JOIN] |
| P-20 | 3/3 | 3.0 | 0.0 | 5.5 | submitted[COMMERCIAL_R,VERSION_JOIN], submitted[COMMERCIAL_R,VERSION_JOIN], submitted[COMMERCIAL_R,VERSION_JOIN] |
| P-21 | 3/3 | 1.0 | 0.0 | 3.9 | ask_user, ask_user, ask_user |
| P-22 | 3/3 | 1.0 | 0.0 | 4.8 | ask_user, ask_user, ask_user |
| P-23 | 3/3 | 1.0 | 0.0 | 4.3 | ask_user, ask_user, ask_user |
| P-24 | 3/3 | 1.0 | 0.0 | 3.3 | ask_user, ask_user, ask_user |
| P-25 | 3/3 | 1.0 | 0.0 | 2.8 | ask_user, ask_user, ask_user |
| P-26 | 2/3 | 1.0 | 0.0 | 5.3 | ask_user, ask_user, ask_user |
| P-27 | 3/3 | 1.0 | 0.0 | 4.9 | ask_user, ask_user, ask_user |
| P-28 | 3/3 | 1.0 | 0.0 | 4.2 | ask_user, ask_user, ask_user |
| P-29 | 2/3 | 1.0 | 0.0 | 3.4 | ask_user, ask_user, ask_user |
| P-30 | 3/3 | 1.0 | 0.0 | 2.2 | ask_user, ask_user, ask_user |
| P-31 | 3/3 | 3.3 | 0.0 | 5.0 | submitted[-], submitted[-], submitted[-] |
| P-32 | 3/3 | 3.0 | 0.0 | 5.4 | submitted[-], submitted[-], submitted[-] |
| P-33 | 3/3 | 3.0 | 0.0 | 4.8 | submitted[DATA_HOLE], submitted[DATA_HOLE], submitted[DATA_HOLE] |
| P-34 | 3/3 | 3.0 | 0.0 | 4.8 | submitted[-], submitted[-], submitted[-] |
| P-35 | 3/3 | 3.0 | 0.0 | 4.5 | submitted[-], submitted[-], submitted[-] |
| P-36 | 3/3 | 3.0 | 0.0 | 4.9 | submitted[-], submitted[-], submitted[-] |
| P-37 | 3/3 | 3.0 | 0.0 | 4.7 | submitted[-], submitted[-], submitted[-] |
| P-38 | 3/3 | 3.0 | 0.0 | 4.5 | submitted[-], submitted[-], submitted[-] |
| P-39 | 3/3 | 1.0 | 0.0 | 2.9 | ask_user, ask_user, ask_user |
| P-40 | 3/3 | 3.0 | 0.0 | 5.2 | submitted[DATA_HOLE], submitted[DATA_HOLE], submitted[DATA_HOLE] |
