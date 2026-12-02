"""Persona response plans: how authorized evidence is framed for the reader.

A plan changes depth, emphasis and vocabulary. It never changes what the user may see;
authorization was decided in SQL before any of this runs.
"""

from pydantic import BaseModel

from vantage_point.contracts import Persona, Section


class ResponsePlan(BaseModel):
    persona: Persona
    audience: str
    lead_with: list[str]
    emphasize_sections: list[Section]
    vocabulary: str
    length: str
    always_include: str = (
        "the incident's critical facts: what broke, how long it lasted, how many were affected"
    )


PLANS: dict[Persona, ResponsePlan] = {
    Persona.ENGINEER: ResponsePlan(
        persona=Persona.ENGINEER,
        audience="an on-call engineer who will fix this or prevent the next one",
        lead_with=[
            "the root-cause mechanism",
            "services, versions and configuration involved",
            "the timeline of detection and recovery",
            "remediation steps and open engineering action items",
        ],
        emphasize_sections=[
            Section.ROOT_CAUSE,
            Section.TIMELINE,
            Section.REMEDIATION,
            Section.ACTION_ITEMS,
        ],
        vocabulary="technical; keep service names, config keys, versions and error codes verbatim",
        length="as long as the evidence needs, up to about 250 words",
    ),
    Persona.MANAGER: ResponsePlan(
        persona=Persona.MANAGER,
        audience="an engineering manager tracking delivery, risk and follow-through",
        lead_with=[
            "a two-sentence summary",
            "impact on customers and the SLA",
            "action items with owner, due date and status",
            "policy obligations and whether they were met",
        ],
        emphasize_sections=[Section.SUMMARY, Section.IMPACT, Section.ACTION_ITEMS],
        vocabulary="plain language; name owners and dates; no stack-level detail",
        length="about 150 words; bullets for action items",
    ),
    Persona.EXECUTIVE: ResponsePlan(
        persona=Persona.EXECUTIVE,
        audience="an executive deciding on budget and risk",
        lead_with=[
            "a one-line bottom line",
            "business impact: customers, orders, revenue, duration",
            "whether it is resolved and what residual risk remains",
        ],
        emphasize_sections=[Section.SUMMARY, Section.IMPACT],
        vocabulary="business terms; mention a service only when the point needs it",
        length="under 100 words",
    ),
}


def plan_for(persona: Persona) -> ResponsePlan:
    return PLANS[Persona(persona)]
