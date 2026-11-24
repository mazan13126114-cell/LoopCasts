from django.db import models


class Course(models.Model):
    LEVEL_CHOICES = [("beginner", "Beginner"), ("intermediate", "Intermediate"), ("advanced", "Advanced")]
    STATUS_CHOICES = [("draft", "Draft"), ("live", "Live"), ("retired", "Retired")]

    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True)
    level = models.CharField(max_length=20, choices=LEVEL_CHOICES, blank=True)
    video_count = models.PositiveIntegerField(default=0)
    duration_minutes = models.PositiveIntegerField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="draft")
    published = models.DateField(null=True, blank=True)
    single_price = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)

    class Meta:
        ordering = ["title"]

    def __str__(self):
        return self.title


class Video(models.Model):
    vimeo_id = models.CharField(max_length=32, unique=True)
    title = models.CharField(max_length=300)
    course = models.ForeignKey(Course, null=True, blank=True, on_delete=models.SET_NULL, related_name="videos")
    duration_seconds = models.PositiveIntegerField(null=True, blank=True)
    privacy = models.CharField(max_length=40, blank=True, help_text='Expected "disable" (domain-restricted).')
    has_chapters = models.BooleanField(default=False)
    has_description = models.BooleanField(default=False)
    has_captions = models.BooleanField(default=False)
    uploaded = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["title"]

    def __str__(self):
        return self.title
