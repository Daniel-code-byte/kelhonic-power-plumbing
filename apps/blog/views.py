from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, render
from django.urls import reverse

from .models import Post


def post_list(request):
    qs = Post.objects.live()
    category = request.GET.get("category", "")
    if category in Post.Category.values:
        qs = qs.filter(category=category)
    else:
        category = ""
    page = Paginator(qs, 9).get_page(request.GET.get("page"))
    return render(request, "blog/list.html", {
        "page_obj": page, "categories": Post.Category.choices, "active_category": category,
        "crumbs": [("Tips & advice", None)],
    })


def post_detail(request, slug):
    post = get_object_or_404(Post.objects.live(), slug=slug)
    return render(request, "blog/detail.html", {
        "post": post,
        "related": Post.objects.live().filter(category=post.category).exclude(pk=post.pk)[:3],
        "crumbs": [("Tips & advice", reverse("blog:list")), (post.title[:40], None)],
    })
