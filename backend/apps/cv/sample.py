"""A made-up CV that is longer than two pages, for checking the renderer where it runs.

It belongs to nobody: an invented person at invented employers, with every character the French
template needs. ``manage.py check_cv_pdf`` lays it out in English and in French, which proves
on a given image that the fonts are there, that the page limit and the dropping work, and that
the text layer reads back as printed.
"""

from __future__ import annotations

from apps.cv.document import Bullet, CvDocument, Entry, Header, Language, Section, period

_EN = [
    "Built a payments reconciliation service in Python that matched 2 million records a day",
    "Designed the event schema shared by four teams, cutting integration defects by 30%",
    "Wrote the on-call runbook and automated six recurring checks with scheduled jobs",
    "Migrated the reporting database to PostgreSQL 16 with no downtime over a weekend",
    "Implemented role-based access control for the internal admin console",
    "Led a team of five engineers through the rewrite of the onboarding flow",
    "Reviewed the vendor's security assessment and tracked its twelve findings to closure",
    "Supervised the work of two contractors on the data export pipeline",
    "Developed a React front end for the support team's case queue",
    "Tested the fraud rules against a year of labelled transactions before release",
    "Coordinated the quarterly release calendar with product and support",
    "Profiled slow queries and added indexes that halved the median page load",
]

_FR = [
    "Conçu un service de rapprochement des paiements en Python traitant 2 millions d’opérations",
    "Rédigé le guide d’astreinte et automatisé six vérifications récurrentes",
    "Migré la base de données de rapports vers PostgreSQL 16 sans interruption de service",
    "Dirigé une équipe de cinq développeurs pendant la refonte du parcours d’inscription",
    "Supervisé le travail de deux contractuels sur l’exportation des données",
    "Élaboré une interface React pour la file d’attente des dossiers du soutien à la clientèle",
    "Coordonné le calendrier trimestriel des mises en production avec l’équipe produit",
    "Révisé l’évaluation de sécurité du fournisseur et suivi ses douze constats jusqu’au bout",
    "Implanté le contrôle d’accès par rôle dans la console d’administration interne",
    "Testé les règles antifraude sur une année d’opérations étiquetées avant leur déploiement",
    "Optimisé les requêtes lentes et ajouté des index qui ont réduit de moitié l’affichage",
    "Créé le schéma d’événements partagé par quatre équipes, réduisant les défauts de 30 %",
]


def sample(language: Language = "en-CA") -> CvDocument:
    lines = _EN if language == "en-CA" else _FR
    roles = [
        ("Senior Software Engineer", "Example Payments Inc.", "2022-04", "", True),
        ("Software Engineer", "Sample Analytics Ltd.", "2019-09", "2022-03", False),
        ("Developer", "Placeholder Logistics Co.", "2017-01", "2019-08", False),
        ("Junior Developer", "Demo Retail Group", "2015-06", "2016-12", False),
        ("Web Developer", "Specimen Media Inc.", "2014-01", "2015-05", False),
        ("Intern", "Illustrative Bank", "2013-05", "2013-08", False),
    ]
    entries = []
    for number, (title, organisation, started, ended, current) in enumerate(roles):
        bullets = [
            Bullet(
                text=line,
                # Older roles go first when the CV is too long, and a role's later lines before
                # its first ones.
                priority=number * 100 + index,
                key=f"r{number}b{index}",
            )
            for index, line in enumerate(lines)
        ]
        entries.append(
            Entry(
                title=title,
                organisation=organisation,
                location="Toronto, ON",
                period=period(started, ended, current, language),
                bullets=bullets,
            )
        )
    return CvDocument(
        language=language,
        header=Header(
            name="Alex Example",
            headline="Software engineer" if language == "en-CA" else "Développeur logiciel",
            location="Toronto, ON",
            email="alex@example.com",
            phone="416-555-0100",
            links=["github.com/example"],
        ),
        summary=(
            "Engineer with ten years of building and running payment and reporting systems."
            if language == "en-CA"
            else "Développeur ayant dix ans d’expérience en systèmes de paiement et de rapports."
        ),
        sections=[
            Section(kind="experience", entries=entries),
            Section(
                kind="education",
                entries=[
                    Entry(
                        title="BSc, Computer Science",
                        organisation="Example University",
                        period=period("2011", "2015", False, language),
                    )
                ],
            ),
        ],
        skills=["Python", "Django", "PostgreSQL", "React", "TypeScript", "Celery"],
        languages=["English (native)", "French (B2)"]
        if language == "en-CA"
        else ["Anglais (langue maternelle)", "Français (B2)"],
    )
