from django.contrib import admin

from .models import Course, Video


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = ("title", "level", "status", "video_count", "duration_minutes", "published", "single_price")
    list_filter = ("level", "status")
    search_fields = ("title", "slug")
    date_hierarchy = "published"
    prepopulated_fields = {"slug": ("title",)}


@admin.register(Video)
class VideoAdmin(admin.ModelAdmin):
    list_display = ("title", "course", "vimeo_id", "privacy", "duration_seconds", "has_captions", "uploaded")
    list_filter = ("privacy", "has_captions", "has_chapters", "has_description")
    search_fields = ("title", "vimeo_id", "course__title")
    date_hierarchy = "uploaded"
    raw_id_fields = ("course",)
