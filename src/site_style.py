"""House style for davidbird.org charts.

Importing this module registers a Plotly template called "davidbird" and makes
it the default, so every chart on the site shares the fonts, colours and
gridlines used by the site theme (theme/custom.scss).

    import site_style                     # sets the default template
    from site_style import save_thumbnail
    save_thumbnail(fig)                   # writes thumbnail.png for the listing card

Explicit colours in a chart (party colours, color_discrete_map, ...) still win;
the template only sets defaults.
"""
from __future__ import annotations

import copy
import sys

import plotly.express as px
import plotly.graph_objects as go
import plotly.io as pio

# Keep in step with theme/custom.scss
INK = "#1f2a37"
MUTED = "#5b6878"
GRID = "#e6eaf0"
PRIMARY = "#2f5d8c"
BLUE = "#3b6ea5"
LIGHT_BLUE = "#9bb7d4"
AMBER = "#e8a33d"

# Categorical order: blues first, amber as the contrast colour, then neutrals.
COLORWAY = [BLUE, AMBER, "#1b4f72", LIGHT_BLUE, "#c0504d", "#5a8f6b", "#8c6bb1", "#9aa5b1"]
FONT = "Inter, system-ui, -apple-system, Segoe UI, Helvetica, Arial, sans-serif"

_template = go.layout.Template(pio.templates["plotly_white"])
_template.layout.update(
    font=dict(family=FONT, size=13, color=INK),
    colorway=COLORWAY,
    paper_bgcolor="rgba(0,0,0,0)",
    plot_bgcolor="rgba(0,0,0,0)",
    # Set the text colour: without it Plotly uses the border colour, which was too faint to read
    hoverlabel=dict(font=dict(family=FONT, size=13, color=INK), bgcolor="white", bordercolor=MUTED),
    legend=dict(font=dict(size=12, color=MUTED), title=dict(font=dict(color=MUTED))),
    xaxis=dict(gridcolor=GRID, zerolinecolor=GRID, linecolor="#c9d1db",
               tickfont=dict(color=MUTED), title=dict(font=dict(color=MUTED))),
    yaxis=dict(gridcolor=GRID, zerolinecolor=GRID, linecolor="#c9d1db",
               tickfont=dict(color=MUTED), title=dict(font=dict(color=MUTED))),
)
pio.templates["davidbird"] = _template
pio.templates.default = "davidbird"
px.defaults.template = "davidbird"


def save_thumbnail(fig: go.Figure, path: str = "thumbnail.png",
                   width: int = 1200, height: int = 675) -> None:
    """Save a clean, label-light copy of a chart as the project's listing image.

    The copy drops the legend and axis titles and uses a white background so
    the cards on the Projects page look like one set. Needs kaleido; if the
    export fails the page still renders and a warning goes to stderr.
    """
    thumb = copy.deepcopy(fig)
    thumb.update_layout(
        width=width, height=height, showlegend=False, title=None,
        paper_bgcolor="white", plot_bgcolor="white",
        font=dict(size=20), margin=dict(l=40, r=40, t=40, b=40),
    )
    thumb.update_xaxes(title=None)
    thumb.update_yaxes(title=None)
    try:
        thumb.write_image(path, scale=1)
    except Exception as exc:  # kaleido or Chrome missing: don't break the render
        print(f"site_style.save_thumbnail: could not write {path}: {exc}", file=sys.stderr)
