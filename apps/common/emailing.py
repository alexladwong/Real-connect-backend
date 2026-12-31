"""Branded transactional email helpers.

Renders templates/emails/notification.html (table-based, inline-CSS layout
that survives Gmail/Outlook/Apple Mail) and sends multipart text+HTML mail.
"""
from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string


def send_branded_email(
    *,
    to: str,
    subject: str,
    title: str,
    paragraphs: list[str],
    eyebrow: str = "Real Connect",
    cta_label: str | None = None,
    cta_url: str | None = None,
    footer_note: str = "If you did not request this, you can safely ignore this email.",
    preheader: str = "",
) -> None:
    context = {
        "title": title,
        "eyebrow": eyebrow,
        "paragraphs": paragraphs,
        "cta_label": cta_label or "Open Real Connect",
        "cta_url": cta_url,
        "footer_note": footer_note,
        "preheader": preheader or title,
    }
    html_body = render_to_string("emails/notification.html", context)

    text_lines = [title, ""]
    text_lines += [f"{p}\n" for p in paragraphs]
    if cta_url:
        text_lines += ["", f"{cta_label or 'Open Real Connect'}: {cta_url}"]
    text_lines += ["", footer_note]
    text_body = "\n".join(text_lines)

    message = EmailMultiAlternatives(
        subject=subject,
        body=text_body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[to],
    )
    message.attach_alternative(html_body, "text/html")
    message.send(fail_silently=False)
