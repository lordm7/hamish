"""Render a form field's widget with correct aria-describedby.

    {% load formfields %}
    {% field_widget field hide_help=True %}

Why not plain {{ field }}: Django points aria-describedby at "<id>_helptext" whenever the
field has help text, even if our template hides that text, which would leave screen
readers pointing at an element that does not exist. Here aria-describedby lists only
what is really on the page: the help text (if shown) and the error block (if any).
The ids match partials/field.html: "<id>_helptext" and "<id>_error".
"""

from django import template

register = template.Library()


@register.simple_tag
def field_widget(field, hide_help=False):
    widget = field.field.widget
    # Django's own attrs: required, disabled, aria-invalid... We replace only describedby.
    attrs = field.build_widget_attrs({}, widget)
    attrs.pop("aria-describedby", None)

    described_by = []
    if field.auto_id:
        if field.help_text and not hide_help:
            described_by.append(f"{field.auto_id}_helptext")
        if field.errors:
            described_by.append(f"{field.auto_id}_error")
        if "id" not in widget.attrs:
            attrs["id"] = field.auto_id
    if described_by:
        attrs["aria-describedby"] = " ".join(described_by)

    # Same call BoundField.as_widget() ends with, minus its describedby logic.
    return widget.render(field.html_name, field.value(), attrs=attrs, renderer=field.form.renderer)
