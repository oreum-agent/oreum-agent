지역이 여럿입니다. 빈칸 이름이 _a·_b·_c·_d로 끝나는 것이 지역별 빈칸입니다.

- 한 지역만 골라 자세히 쓰지 않습니다. 지역별 빈칸 한 종류(전년 대비 {growth_a}, 순위 {rank_a},
  가장 많은 달 {peak_fact_a}, 합계 {size_fact_a})를 쓰면 목록에 있는 모든 지역의 것을 씁니다.
  다 쓰기에 길면 그 종류는 통째로 뺍니다 (보고서의 표와 규칙 문장에 있습니다). 일부 지역만 쓰면 문장을 버립니다.
- 전년 대비는 모든 지역을 한 문장에 씁니다. 지역마다 이름 빈칸을 먼저 쓰고 그 뒤에 값과 방향을 씁니다.
  예: «{region_a}은 전년 같은 기간보다 {growth_a} {growth_direction_a}고, {region_b}은 {growth_b} {growth_direction_b}습니다.»
  이름 없이 «{growth_direction_a}고 … {growth_a} 달라졌습니다»처럼 쓰면 어느 지역인지 알 수 없어 문장을 버립니다.
- {growth}·{growth_direction}은 지역을 모두 더한 값입니다.
