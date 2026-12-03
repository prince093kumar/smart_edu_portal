from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone
from django.db.models import Q, Count
from django.core.paginator import Paginator
from apps.accounts.mixins import TeacherRequiredMixin, VerifiedTeacherRequiredMixin, block_check_response
from django.views.generic import CreateView, UpdateView
from apps.assessments.models import Attempt, Submission
from .models import Course, Category, Module, Lesson, Enrollment, LessonProgress
from .forms import CourseForm, ModuleForm, LessonForm

def course_list(request):
    courses = Course.objects.filter(is_approved=True, is_published=True)
    categories = Category.objects.all()
    query = request.GET.get('q', '')
    category_slug = request.GET.get('category', '')

    if query:
        courses = courses.filter(
            Q(title__icontains=query) | Q(description__icontains=query)
        )
    if category_slug:
        courses = courses.filter(category__slug=category_slug)

    paginator = Paginator(courses, 6)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    context = {
        'courses': page_obj,
        'page_obj': page_obj,
        'categories': categories,
        'query': query,
        'selected_category': category_slug,
    }
    return render(request, 'courses/course_list.html', context)


def course_detail(request, slug):
    course = get_object_or_404(Course, slug=slug)

    # Unapproved or unpublished courses are restricted to instructor/author and superuser
    if not (course.is_approved and course.is_published):
        can_preview = (
            request.user.is_authenticated and 
            (request.user == course.teacher or request.user.is_superuser)
        )
        if not can_preview:
            messages.warning(request, 'This course is pending administrator approval before public release.')
            return redirect('courses:list')

    is_enrolled = False
    progress = 0

    if request.user.is_authenticated:
        is_enrolled = Enrollment.objects.filter(student=request.user, course=course).exists()
        if is_enrolled:
            progress = course.get_progress(request.user)

    modules = course.modules.prefetch_related('lessons').all()

    # Assessments & course-linked ideas
    quizzes = list(course.quizzes.all()) if hasattr(course, 'quizzes') else []
    assignments = list(course.assignments.all()) if hasattr(course, 'assignments') else []
    linked_ideas = course.linked_ideas.select_related('author').all()[:6]

    # Attach student's own marks & status for each quiz and assignment
    attempts_by_quiz = {}
    submissions_by_assignment = {}
    if request.user.is_authenticated and request.user.is_student:
        for att in Attempt.objects.filter(student=request.user, quiz__in=quizzes).order_by('-taken_on'):
            attempts_by_quiz.setdefault(att.quiz_id, []).append(att)
        for sub in Submission.objects.filter(student=request.user, assignment__in=assignments):
            submissions_by_assignment[sub.assignment_id] = sub

    quiz_items = []
    for quiz in quizzes:
        user_attempts = attempts_by_quiz.get(quiz.id, [])
        latest_attempt = user_attempts[0] if user_attempts else None
        best_attempt = max(user_attempts, key=lambda a: a.score) if user_attempts else None
        quiz_items.append({
            'quiz': quiz,
            'attempts_count': len(user_attempts),
            'latest_attempt': latest_attempt,
            'best_attempt': best_attempt,
        })

    assignment_items = []
    for assignment in assignments:
        sub = submissions_by_assignment.get(assignment.id)
        assignment_items.append({
            'assignment': assignment,
            'submission': sub,
        })

    context = {
        'course': course,
        'modules': modules,
        'is_enrolled': is_enrolled,
        'progress': progress,
        'quizzes': quizzes,
        'assignments': assignments,
        'quiz_items': quiz_items,
        'assignment_items': assignment_items,
        'linked_ideas': linked_ideas,
    }
    return render(request, 'courses/course_detail.html', context)


@login_required
def enroll(request, slug):
    blocked = block_check_response(request)
    if blocked:
        return blocked
    course = get_object_or_404(Course, slug=slug, is_approved=True, is_published=True)
    if not request.user.is_student:
        messages.error(request, 'Only student accounts can enroll in courses.')
        return redirect('courses:detail', slug=slug)

    if Enrollment.objects.filter(student=request.user, course=course).exists():
        messages.info(request, f'You are already enrolled in "{course.title}".')
        return redirect('courses:detail', slug=slug)

    if request.method != 'POST':
        return redirect('courses:detail', slug=slug)

    # Validate Enrollment ID if required by teacher
    if course.requires_enrollment_id:
        entered_id = request.POST.get('enrollment_id', '').strip()
        if not entered_id or entered_id != course.enrollment_id.strip():
            messages.error(
                request,
                'Invalid Enrollment ID. Please enter the exact Enrollment ID provided by your instructor.'
            )
            return redirect('courses:detail', slug=slug)

    Enrollment.objects.create(student=request.user, course=course)
    messages.success(request, f'Successfully enrolled in "{course.title}"!')
    return redirect('courses:detail', slug=slug)


@login_required
def lesson_detail(request, slug, lesson_id):
    blocked = block_check_response(request)
    if blocked:
        return blocked
    course = get_object_or_404(Course, slug=slug)
    lesson = get_object_or_404(Lesson, id=lesson_id, module__course=course)

    if request.user.is_student:
        if not Enrollment.objects.filter(student=request.user, course=course).exists():
            messages.warning(request, 'Please enroll in the course to view lesson material.')
            return redirect('courses:detail', slug=slug)

    progress = None
    if request.user.is_student:
        progress, _ = LessonProgress.objects.get_or_create(student=request.user, lesson=lesson)

    # Next / prev navigation
    all_lessons = list(Lesson.objects.filter(module__course=course).order_by('module__order', 'order', 'id'))
    current_idx = all_lessons.index(lesson) if lesson in all_lessons else 0
    prev_lesson = all_lessons[current_idx - 1] if current_idx > 0 else None
    next_lesson = all_lessons[current_idx + 1] if current_idx < len(all_lessons) - 1 else None

    context = {
        'course': course,
        'lesson': lesson,
        'progress': progress,
        'prev_lesson': prev_lesson,
        'next_lesson': next_lesson,
    }
    return render(request, 'courses/lesson_detail.html', context)


@login_required
def mark_complete(request, slug, lesson_id):
    course = get_object_or_404(Course, slug=slug)
    lesson = get_object_or_404(Lesson, id=lesson_id, module__course=course)

    if request.user.is_student and request.method == 'POST':
        progress, _ = LessonProgress.objects.get_or_create(student=request.user, lesson=lesson)
        progress.completed = True
        progress.completed_on = timezone.now()
        progress.save()
        messages.success(request, f'Nice job! Lesson "{lesson.title}" marked as finished.')

    return redirect('courses:lesson', slug=slug, lesson_id=lesson_id)


# Teacher course management
class CourseCreateView(VerifiedTeacherRequiredMixin, CreateView):
    model = Course
    form_class = CourseForm
    template_name = 'courses/course_form.html'

    def form_valid(self, form):
        form.instance.teacher = self.request.user
        if self.request.user.is_superuser:
            form.instance.is_approved = True
            messages.success(self.request, 'Course created and approved by administrator!')
        else:
            form.instance.is_approved = False
            messages.info(
                self.request,
                'Course draft created! It is now pending administrator review and approval before becoming visible to students.'
            )
        return super().form_valid(form)

    def get_success_url(self):
        return f"/courses/{self.object.slug}/"


class CourseUpdateView(TeacherRequiredMixin, UpdateView):
    model = Course
    form_class = CourseForm
    template_name = 'courses/course_form.html'

    def dispatch(self, request, *args, **kwargs):
        blocked = block_check_response(request, 'dashboard:teacher')
        if blocked:
            return blocked
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        if self.request.user.is_superuser:
            return Course.objects.all()
        return Course.objects.filter(teacher=self.request.user)

    def form_valid(self, form):
        messages.success(self.request, 'Course updated successfully!')
        return super().form_valid(form)

    def get_success_url(self):
        return f"/courses/{self.object.slug}/"


@login_required
def add_module(request, slug):
    blocked = block_check_response(request, 'dashboard:teacher')
    if blocked:
        return blocked
    course = get_object_or_404(Course, slug=slug, teacher=request.user)
    if not request.user.is_verified_teacher:
        messages.warning(request, 'Your instructor account is pending administrator verification. You cannot modify curriculum.')
        return redirect('courses:teacher_courses')
    if request.method == 'POST':
        form = ModuleForm(request.POST)
        if form.is_valid():
            module = form.save(commit=False)
            module.course = course
            module.save()
            messages.success(request, f'Module "{module.title}" created!')
            return redirect('courses:detail', slug=slug)
    else:
        form = ModuleForm()
    return render(request, 'courses/module_form.html', {'form': form, 'course': course})


@login_required
def add_lesson(request, slug, module_id):
    blocked = block_check_response(request, 'dashboard:teacher')
    if blocked:
        return blocked
    course = get_object_or_404(Course, slug=slug, teacher=request.user)
    module = get_object_or_404(Module, id=module_id, course=course)
    if not request.user.is_verified_teacher:
        messages.warning(request, 'Your instructor account is pending administrator verification. You cannot modify curriculum.')
        return redirect('courses:teacher_courses')
    if request.method == 'POST':
        form = LessonForm(request.POST, request.FILES)
        if form.is_valid():
            lesson = form.save(commit=False)
            lesson.module = module
            lesson.save()
            messages.success(request, f'Lesson "{lesson.title}" added!')
            return redirect('courses:detail', slug=slug)
    else:
        form = LessonForm()
    return render(request, 'courses/lesson_form.html', {'form': form, 'course': course, 'module': module})


@login_required
def teacher_courses(request):
    if not (request.user.is_teacher or request.user.is_superuser):
        messages.error(request, 'Only teachers can access instructor view.')
        return redirect('dashboard:home')
    courses = Course.objects.filter(teacher=request.user).annotate(
        enrolled_count=Count('enrollments', distinct=True)
    )
    is_verified = request.user.is_verified_teacher
    return render(request, 'courses/teacher_courses.html', {
        'courses': courses,
        'is_verified': is_verified,
    })


@login_required
def course_students(request, slug=None):
    if not (request.user.is_teacher or request.user.is_superuser):
        messages.error(request, 'Only teachers can view enrolled student details.')
        return redirect('dashboard:home')

    teacher_courses_list = (
        Course.objects.all() if request.user.is_superuser
        else Course.objects.filter(teacher=request.user)
    )

    if slug:
        if request.user.is_superuser:
            course = get_object_or_404(Course, slug=slug)
        else:
            course = get_object_or_404(Course, slug=slug, teacher=request.user)
    else:
        selected_slug = request.GET.get('course', '').strip()
        if selected_slug:
            course = get_object_or_404(teacher_courses_list, slug=selected_slug)
        else:
            course = teacher_courses_list.first()

    student_records = []
    quizzes = []
    assignments = []
    query = request.GET.get('q', '').strip()

    if course:
        enrollments = Enrollment.objects.filter(course=course).select_related(
            'student', 'student__student_profile'
        ).order_by('student__id')

        if query:
            q_filter = (
                Q(student__username__icontains=query)
                | Q(student__first_name__icontains=query)
                | Q(student__last_name__icontains=query)
                | Q(student__email__icontains=query)
            )
            if query.isdigit():
                q_filter |= Q(student__id=int(query))
            enrollments = enrollments.filter(q_filter)

        quizzes = list(course.quizzes.all())
        assignments = list(course.assignments.all())
        total_lessons = course.total_lessons

        # Pre-fetch lesson completions, quiz attempts, and assignment submissions
        completed_counts = dict(
            LessonProgress.objects.filter(
                lesson__module__course=course,
                completed=True
            ).values('student_id').annotate(cnt=Count('id')).values_list('student_id', 'cnt')
        )

        attempts_map = {}
        for att in Attempt.objects.filter(quiz__in=quizzes).order_by('-taken_on'):
            attempts_map.setdefault((att.student_id, att.quiz_id), []).append(att)

        submissions_map = {}
        for sub in Submission.objects.filter(assignment__in=assignments):
            submissions_map[(sub.student_id, sub.assignment_id)] = sub

        for enr in enrollments:
            student = enr.student
            completed_lessons = completed_counts.get(student.id, 0)
            progress = min(100, int((completed_lessons / total_lessons) * 100)) if total_lessons > 0 else 0
            if progress >= 100:
                course_status = 'Completed'
            elif progress > 0:
                course_status = 'In Progress'
            else:
                course_status = 'Not Started'

            quiz_records = []
            for quiz in quizzes:
                atts = attempts_map.get((student.id, quiz.id), [])
                latest_att = atts[0] if atts else None
                best_att = max(atts, key=lambda a: a.score) if atts else None
                quiz_records.append({
                    'quiz': quiz,
                    'attended': bool(atts),
                    'attempts_count': len(atts),
                    'latest_attempt': latest_att,
                    'best_attempt': best_att,
                })

            assignment_records = []
            for assignment in assignments:
                sub = submissions_map.get((student.id, assignment.id))
                if sub and sub.marks is not None:
                    a_status = 'Graded'
                elif sub:
                    a_status = 'Submitted'
                else:
                    a_status = 'Not Submitted'
                assignment_records.append({
                    'assignment': assignment,
                    'submission': sub,
                    'status': a_status,
                })

            student_records.append({
                'student': student,
                'profile': getattr(student, 'student_profile', None),
                'enrolled_on': enr.enrolled_on,
                'completed_lessons': completed_lessons,
                'total_lessons': total_lessons,
                'progress': progress,
                'course_status': course_status,
                'quiz_records': quiz_records,
                'assignment_records': assignment_records,
            })

    return render(request, 'courses/course_students.html', {
        'course': course,
        'teacher_courses_list': teacher_courses_list,
        'student_records': student_records,
        'quizzes': quizzes,
        'assignments': assignments,
        'query': query,
        'is_verified': request.user.is_verified_teacher,
    })
