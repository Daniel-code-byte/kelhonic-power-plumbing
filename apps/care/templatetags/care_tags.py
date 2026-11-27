from django import template

register = template.Library()


@register.filter
def includes_for(plan, lang):
    return plan.includes_list(lang)
