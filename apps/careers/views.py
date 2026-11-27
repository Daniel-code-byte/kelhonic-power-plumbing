from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from apps.core.utils import is_rate_limited

from .forms import JobApplicationForm
from .models import JobVacancy
from .services import submit_application


def vacancy_list(request):
    vacancies = JobVacancy.objects.open().select_related("country")
    return render(request, "website/careers.html", {"vacancies": vacancies, "crumbs": [("Careers", None)]})


@require_http_methods(["GET", "POST"])
def vacancy_detail(request, slug):
    vacancy = get_object_or_404(JobVacancy.objects.filter(is_published=True, is_archived=False), slug=slug)
    form = None
    if vacancy.is_open:
        if request.method == "POST":
            form = JobApplicationForm(request.POST, request.FILES, vacancy=vacancy)
            if is_rate_limited(request, "application"):
                messages.error(request, "Too many submissions from your network. Please try again later.")
            elif form.is_valid():
                application = submit_application(form, vacancy, request)
                messages.success(
                    request,
                    f"Thank you, {application.full_name.split()[0]}. Your application ({application.reference}) has been received.",
                )
                return redirect(vacancy.get_absolute_url() + "#apply")
            else:
                messages.error(request, "Please correct the highlighted fields.")
        else:
            form = JobApplicationForm(vacancy=vacancy)
    return render(request, "website/career_detail.html", {"vacancy": vacancy, "form": form,
         "crumbs": [("Careers", reverse("careers:list")), (vacancy.title, None)]})
