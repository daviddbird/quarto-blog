"""Data centre queue figures from Ofgem's analysis (published 7 December 2026).

Ofgem, "Demand Connections: Data Centre Queue Analysis",
https://www.ofgem.gov.uk/sites/default/files/2026-12/Queue-analysis-publication.pdf
Open Government Licence. Ofgem publishes no data annex, so these are typed in
from the text and tables of the PDF. Check against the PDF before publishing.
"""
import pandas as pd

# Transmission-connected data centre demand by transmission owner (p.13)
TRANSMISSION_BY_TO = pd.DataFrame(
    [("NGET", 50.0, 147), ("SPT", 7.1, 22), ("SHET", 1.2, 2)],
    columns=["host_to", "dc_gw", "dc_projects"],
)

# Distribution-connected data centre demand by network operator (pp.17-18)
DISTRIBUTION_BY_DNO = pd.DataFrame(
    [("UKPN", 8.6, 94), ("SSEN", 2.9, 42), ("NPG", 2.4, 15), ("NGED", 2.3, 34),
     ("SPENW", 0.8, 10), ("SPEN", 0.3, 5), ("IDNOs", 0.1, 2)],
    columns=["dno", "dc_gw", "dc_projects"],
)

# Headline totals (executive summary)
TOTAL_GW = 75.8
TOTAL_PROJECTS = 373
TRANSMISSION_GW = 58.3
DISTRIBUTION_GW = 17.5
BY_2030_GW = 8.2
# Transmission queue by progression stage (p.11, chart; status shares in text):
# land rights secured 28.0 GW (48%), unknown 20.0 GW (34%), construction 1.7 GW (3%).
# Transmission only: Ofgem gives no construction capacity for distribution projects.
# Stages self-reported by developers via a NESO information request, March 2026.
# Checked against the PDF, 20 December 2026.
TRANSMISSION_UNDER_CONSTRUCTION_GW = 1.7
