"""Public quotation signing link (for clients without a portal account)."""
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache

from apps.core.utils import is_rate_limited

from . import esign
from .forms import QuoteSignForm
from .models import QuotationSignature


@never_cache
def quote_sign(request, token):
    q = esign.quotation_from_token(token)
    if q is None:
        raise Http404
    form = QuoteSignForm(request.POST or None, ask_email=True, initial={"signer_email": q.client.email})
    if request.method == "POST" and form.is_valid():
        if is_rate_limited(request, "quote_sign"):
            messages.error(request, "Too many attempts. Please try again later.")
        else:
            d = form.cleaned_data
            try:
                esign.sign(q, name=d["signer_name"], title=d["signer_title"], email=d.get("signer_email", ""),
                           png=esign.clean_signature_png(d["signature"]), agreed=d["agree"], request=request,
                           user=request.user if request.user.is_authenticated and request.user.user_type == "client" else None,
                           method=QuotationSignature.Method.LINK)
                messages.success(request, "Thank you. Your signed quotation has been recorded and a copy is on its way by email.")
                return redirect("quote_sign", token=token)
            except ValidationError as exc:
                form.add_error(None, exc.messages[0])
    return render(request, "quotations/sign.html", _context(q, form, token))


def _context(q, form, token):
    from django.utils import timezone
    return {"q": q, "items": q.items.all(), "form": form, "token": token, "today": timezone.localdate(),
            **esign.record_context(q)}
