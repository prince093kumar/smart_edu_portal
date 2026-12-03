from django.db import models
from django.conf import settings
from django.utils.text import slugify
from apps.common.validators import validate_file_size, validate_document_extension

class Category(models.Model):
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=100, unique=True, blank=True)
    description = models.TextField(blank=True)

    class Meta:
        verbose_name_plural = 'Categories'
        ordering = ['name']

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Course(models.Model):
    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=200, unique=True, blank=True)
    description = models.TextField()
    teacher = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='created_courses',
        limit_choices_to={'role': 'teacher'},
    )
    category = models.ForeignKey(Category, on_delete=models.SET_NULL, null=True, blank=True, related_name='courses')
    thumbnail = models.ImageField(upload_to='course_thumbnails/', blank=True, null=True)
    enrollment_id = models.CharField(
        max_length=50,
        blank=True,
        default='',
        verbose_name='Enrollment ID',
        help_text='Optional Enrollment ID. If set, students must enter this ID to enroll. Leave blank for open access.'
    )
    is_published = models.BooleanField(default=False)
    is_approved = models.BooleanField(
        default=False,
        verbose_name='Approved by Admin',
        help_text='Admin approval is required for this course to be visible and accessible to students.'
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='approved_courses',
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    created_on = models.DateTimeField(auto_now_add=True)
    updated_on = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_on']

    def save(self, *args, **kwargs):
        if not self.slug:
            base_slug = slugify(self.title) or 'course'
            slug = base_slug
            counter = 1
            while Course.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug = f"{base_slug}-{counter}"
                counter += 1
            self.slug = slug
        super().save(*args, **kwargs)

    def __str__(self):
        return self.title

    @property
    def is_public(self):
        """Course is public to students if and only if approved by admin and published."""
        return self.is_approved and self.is_published

    @property
    def requires_enrollment_id(self):
        return bool(self.enrollment_id and self.enrollment_id.strip())

    @property
    def total_lessons(self):
        return Lesson.objects.filter(module__course=self).count()

    def get_progress(self, user):
        if not user.is_authenticated:
            return 0
        total = self.total_lessons
        if total == 0:
            return 0
        completed = LessonProgress.objects.filter(
            student=user,
            lesson__module__course=self,
            completed=True
        ).count()
        return min(100, int((completed / total) * 100))


class Module(models.Model):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='modules')
    title = models.CharField(max_length=200)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['order', 'id']

    def __str__(self):
        return f"{self.course.title} - {self.title}"


class Lesson(models.Model):
    module = models.ForeignKey(Module, on_delete=models.CASCADE, related_name='lessons')
    title = models.CharField(max_length=200)
    content = models.TextField(blank=True, help_text='Detailed lesson notes/markdown/HTML')
    video_url = models.URLField(blank=True, help_text='Optional embedded video link')
    file = models.FileField(
        upload_to='lesson_files/', blank=True, null=True, 
        help_text='PDF / slide notes',
        validators=[validate_file_size, validate_document_extension]
    )
    order = models.PositiveIntegerField(default=0)
    created_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['order', 'id']

    def __str__(self):
        return self.title


class Enrollment(models.Model):
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='enrollments',
    )
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='enrollments')
    enrolled_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('student', 'course')

    def __str__(self):
        return f"{self.student.username} in {self.course.title}"


class LessonProgress(models.Model):
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='lesson_progress',
    )
    lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE, related_name='progress')
    completed = models.BooleanField(default=False)
    completed_on = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ('student', 'lesson')

    def __str__(self):
        status = 'Completed' if self.completed else 'In Progress'
        return f"{self.student.username} - {self.lesson.title}: {status}"
