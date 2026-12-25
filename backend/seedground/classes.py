"""Default visual classes for seed inspection. Each dataset gets its own editable copy.

Groups: healthy, defect (a problem with a crop seed), foreign (anything that is not the crop).
"""

DEFAULT_CLASSES = [
    {"name": "healthy seed", "group": "healthy"},
    {"name": "broken seed", "group": "defect"},
    {"name": "cracked seed", "group": "defect"},
    {"name": "shrivelled seed", "group": "defect"},
    {"name": "discoloured seed", "group": "defect"},
    {"name": "mouldy seed", "group": "defect"},
    {"name": "insect-damaged seed", "group": "defect"},
    {"name": "sprouted seed", "group": "defect"},
    {"name": "other crop seed", "group": "foreign"},
    {"name": "weed seed", "group": "foreign"},
    {"name": "inert matter", "group": "foreign"},
]

# Keep in step with GROUPS in frontend/src/api.ts.
GROUP_STYLE = {
    "healthy": {"title": "Healthy", "color": "#067647", "color_name": "Green", "meaning": "a good seed with no visible problem"},
    "defect": {"title": "Defect", "color": "#d92d20", "color_name": "Red", "meaning": "a crop seed with a visible problem"},
    "foreign": {"title": "Foreign", "color": "#175cd3", "color_name": "Blue", "meaning": "not the crop: other seeds, weed seeds, stones or debris"},
    "": {"title": "No class", "color": "#7f56d9", "color_name": "Purple", "meaning": "outlined, but nobody has chosen a class yet"},
}
