PY = uv run python -m mergers
# steps that need inputs placed by hand (DATA.md); without them the file from the repository stays in data/derived
KEEP = || echo "  skipped: needs inputs placed by hand (DATA.md), data/derived keeps the file from the repository"

.PHONY: data results figures

data:
	$(PY).fetch

results:
	$(PY).adjacency
	$(PY).costs
	$(PY).styria_transition_net
	$(PY).commuters
	$(PY).styria_control
	$(PY).free_riding
	$(PY).coop2016
	$(PY).party_labels
	$(PY).personnel $(KEEP)
	$(PY).school_closures
	$(PY).styria_checks
	$(PY).styria_clean_controls
	$(PY).styria_compare
	$(PY).styria_elections
	$(PY).styria_euros
	$(PY).styria_fag
	$(PY).styria_gross_no14
	$(PY).styria_group8
	$(PY).styria_groups
	$(PY).styria_names
	$(PY).styria_no_buildings
	$(PY).styria_outcomes
	$(PY).styria_transfers
	$(PY).styria_transfers_2024 $(KEEP)
	$(PY).styria_long_run
	$(PY).styria_transition
	$(PY).styria_voluntary
	$(PY).overview
	$(PY).styria
	$(PY).scale_weighted
	$(PY).regions
	$(PY).cuts_outside
	$(PY).pareto
	$(PY).sensitivity
	$(PY).turnout
	$(PY).turnout_split
	$(PY).pop2050
	$(PY).coop_areas
	$(PY).coop_montafon
	$(PY).elections
	$(PY).ratio
	$(PY).roads
	$(PY).drive_time_check
	$(PY).fire_brigades
	$(PY).mayors
	$(PY).status_quo_trend
	$(PY).building_land
	$(PY).club_grants $(KEEP)
	$(PY).council_seats
	$(PY).sitting_fees
	$(PY).population_2024
	$(PY).cross_border
	$(PY).debt
	$(PY).holdings
	$(PY).state_grants
	$(PY).second_homes $(KEEP)
	$(PY).street_names
	$(PY).structural_fund
	$(PY).unions
	$(PY).border_pairs
	$(PY).fag
	$(PY).fees $(KEEP)
	$(PY).investment $(KEEP)
	$(PY).size_trends $(KEEP)
	$(PY).tourism_budget $(KEEP)
	$(PY).municipal_accounts_pdf $(KEEP)
	$(PY).organs_styria_check
	$(PY).childcare $(KEEP)
	$(PY).dissimilarity
	$(PY).infrastructure $(KEEP)
	$(PY).payroll_tax
	$(PY).fiscal_capacity
	$(PY).size_groups
	$(PY).coop_spending
	$(PY).resort_class
	$(PY).structural_fund_bmf
	$(PY).mittelberg
	$(PY).profiles
	$(PY).robustness
	$(PY).seat_distance
	$(PY).transit $(KEEP)
	$(PY).voluntary
	$(PY).balance
	$(PY).base_amount $(KEEP)
	$(PY).boundaries
	$(PY).elected_bodies $(KEEP)
	$(PY).organ_years
	$(PY).grant_clawback $(KEEP)
	$(PY).referendum_hurdle
	$(PY).savings_2024 $(KEEP)
	$(PY).savings_2024_low $(KEEP)
	$(PY).mayor_pay
	$(PY).styria_no2014
	$(PY).total_spending_2024 $(KEEP)
	$(PY).styria_bootstrap
	$(PY).services
	$(PY).size_duties
	$(PY).social_fund
	$(PY).tourism
	$(PY).veto_pattern
	$(PY).water_bodies
	$(PY).size_grants $(KEEP)
	$(PY).local_heads
	$(PY).styria_size_limit
	$(PY).fiscal_stress
	$(PY).balance_2024
	$(PY).balance_2024 --low
	$(PY).merger_grant
	$(PY).mittelberg_2024
	$(PY).per_capita
	$(PY).figures
	$(PY).maps
	$(PY).figure_money
	$(PY).figure_organs
	$(PY).figure_share
	$(PY).figure_drive
	$(PY).figure_sections
	uv run pytest

figures:
	$(PY).figures
	$(PY).maps
	$(PY).figure_money
	$(PY).figure_organs
	$(PY).figure_share
	$(PY).figure_drive
	$(PY).figure_sections
