from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone
from django.db.models import Count, Q
from apps.courses.models import Course, Enrollment, LessonProgress
from apps.assessments.models import Attempt, Submission, Assignment, Quiz
from apps.innovation.models import Idea, IdeaVote
from apps.accounts.models import User, StudentProfile, TeacherProfile
from apps.notifications.models import Notification


def _is_admin(user):
    return user.is_admin_user or user.is_superuser


@login_required
def dashboard_home(request):
    if request.user.is_admin_user:
        return redirect('dashboard:admin')
    elif request.user.is_teacher:
        return redirect('dashboard:teacher')
    else:
        return redirect('dashboard:student')


@login_required
def student_dashboard(request):
    enrollments = Enrollment.objects.filter(student=request.user).select_related('course')
    enrolled_courses = []
    for enr in enrollments:
        progress = enr.course.get_progress(request.user)
        enrolled_courses.append({
            'course': enr.course,
            'enrolled_on': enr.enrolled_on,
            'progress': progress,
        })

    recent_attempts = Attempt.objects.filter(student=request.user).select_related('quiz__course')[:5]
    recent_submissions = Submission.objects.filter(student=request.user).select_related('assignment__course')[:5]
    my_ideas = Idea.objects.filter(author=request.user).prefetch_related('votes')[:5]

    completed_courses_count = sum(1 for c in enrolled_courses if c['progress'] >= 100)
    avg_quiz_score = round(sum(a.score for a in recent_attempts) / len(recent_attempts), 1) if recent_attempts else 0

    return render(request, 'dashboard/student.html', {
        'enrolled_courses': enrolled_courses,
        'recent_attempts': recent_attempts,
        'recent_submissions': recent_submissions,
        'my_ideas': my_ideas,
        'completed_courses_count': completed_courses_count,
        'avg_quiz_score': avg_quiz_score,
    })


@login_required
def teacher_dashboard(request):
    if not (request.user.is_teacher or request.user.is_superuser):
        return redirect('dashboard:student')

    courses = Course.objects.filter(teacher=request.user).annotate(
        enrolled_count=Count('enrollments', distinct=True)
    )
    total_students = Enrollment.objects.filter(course__in=courses).values('student').distinct().count()

    pending_submissions = Submission.objects.filter(
        assignment__course__in=courses,
        marks__isnull=True
    ).select_related('assignment', 'student')[:10]

    pending_ideas = Idea.objects.filter(
        course__in=courses,
        status='submitted'
    ).select_related('author', 'course')[:5]

    total_quizzes = Quiz.objects.filter(course__in=courses).count()
    is_verified = request.user.is_verified_teacher

    return render(request, 'dashboard/teacher.html', {
        'courses': courses,
        'total_students': total_students,
        'pending_submissions': pending_submissions,
        'pending_ideas': pending_ideas,
        'total_quizzes': total_quizzes,
        'is_verified': is_verified,
    })


@login_required
def admin_dashboard(request):
    if not _is_admin(request.user):
        return redirect('dashboard:home')

    query = request.GET.get('q', '').strip()
    active_tab = request.GET.get('tab', 'overview').strip()

    total_users = User.objects.count()
    total_students = User.objects.filter(role='student').count()
    total_teachers = User.objects.filter(role='teacher').count()
    total_courses = Course.objects.count()
    total_ideas = Idea.objects.count()
    total_attempts = Attempt.objects.count()
    total_submissions = Submission.objects.count()
    blocked_users_count = User.objects.filter(is_blocked=True).count()

    # Unverified instructors awaiting admin verification
    pending_teachers = User.objects.filter(
        role='teacher',
        teacher_profile__is_verified=False
    ).select_related('teacher_profile').order_by('-date_joined')

    # Courses awaiting admin approval
    pending_courses = Course.objects.filter(
        is_approved=False
    ).select_related('teacher', 'category').order_by('-created_on')

    # Full Teacher & Student directories with details
    teachers = User.objects.filter(role='teacher').select_related('teacher_profile').annotate(
        courses_count=Count('created_courses', distinct=True)
    ).order_by('-date_joined')

    students = User.objects.filter(role='student').select_related('student_profile').annotate(
        enrollments_count=Count('enrollments', distinct=True),
        attempts_count=Count('quiz_attempts', distinct=True)
    ).order_by('-date_joined')

    all_courses = Course.objects.select_related('teacher', 'category').annotate(
        enrolled_count=Count('enrollments', distinct=True)
    ).order_by('-created_on')

    if query:
        user_q = (
            Q(username__icontains=query)
            | Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
            | Q(email__icontains=query)
        )
        if query.isdigit():
            user_q |= Q(id=int(query))
        teachers = teachers.filter(
            user_q | Q(teacher_profile__department__icontains=query) | Q(teacher_profile__qualification__icontains=query)
        )
        students = students.filter(
            user_q | Q(student_profile__institution__icontains=query) | Q(student_profile__class_name__icontains=query)
        )
        all_courses = all_courses.filter(
            Q(title__icontains=query)
            | Q(teacher__username__icontains=query)
            | Q(enrollment_id__icontains=query)
        )

    return render(request, 'dashboard/admin.html', {
        'total_users': total_users,
        'total_students': total_students,
        'total_teachers': total_teachers,
        'total_courses': total_courses,
        'total_ideas': total_ideas,
        'total_attempts': total_attempts,
        'total_submissions': total_submissions,
        'blocked_users_count': blocked_users_count,
        'pending_teachers': pending_teachers,
        'pending_courses': pending_courses,
        'teachers': teachers,
        'students': students,
        'all_courses': all_courses,
        'query': query,
        'active_tab': active_tab,
    })


@login_required
def admin_user_detail(request, user_id):
    if not _is_admin(request.user):
        messages.error(request, 'Only administrators can inspect user details.')
        return redirect('dashboard:home')

    target_user = get_object_or_404(User, id=user_id)
    teacher_profile = None
    student_profile = None
    authored_courses = []
    enrolled_courses = []
    quiz_attempts = []
    submissions = []

    if target_user.is_teacher:
        teacher_profile, _ = TeacherProfile.objects.get_or_create(user=target_user)
        authored_courses = Course.objects.filter(teacher=target_user).annotate(
            enrolled_count=Count('enrollments', distinct=True)
        ).order_by('-created_on')
    elif target_user.is_student:
        student_profile, _ = StudentProfile.objects.get_or_create(user=target_user)
        enrollments = Enrollment.objects.filter(student=target_user).select_related('course', 'course__teacher')
        for enr in enrollments:
            enrolled_courses.append({
                'course': enr.course,
                'enrolled_on': enr.enrolled_on,
                'progress': enr.course.get_progress(target_user),
            })
        quiz_attempts = Attempt.objects.filter(student=target_user).select_related('quiz', 'quiz__course')
        submissions = Submission.objects.filter(student=target_user).select_related('assignment', 'assignment__course')

    return render(request, 'dashboard/admin_user_detail.html', {
        'target_user': target_user,
        'teacher_profile': teacher_profile,
        'student_profile': student_profile,
        'authored_courses': authored_courses,
        'enrolled_courses': enrolled_courses,
        'quiz_attempts': quiz_attempts,
        'submissions': submissions,
    })


@login_required
def block_user(request, user_id):
    if not _is_admin(request.user):
        messages.error(request, 'Only administrators can block users.')
        return redirect('dashboard:home')

    if request.method == 'POST':
        target_user = get_object_or_404(User, id=user_id)
        if target_user.is_superuser or target_user.role == User.Role.ADMIN or target_user == request.user:
            messages.error(request, 'Administrator accounts cannot be blocked.')
        else:
            reason = request.POST.get('block_reason', '').strip()
            if not reason:
                reason = 'Account suspended by administrator.'
            target_user.is_blocked = True
            target_user.block_reason = reason
            target_user.blocked_at = timezone.now()
            target_user.save()
            Notification.objects.create(
                user=target_user,
                message=f"Your account has been blocked by an administrator. Reason: {reason}",
                link="/dashboard/"
            )
            messages.warning(request, f"User '@{target_user.username}' has been blocked. Reason: {reason}")

    next_url = request.POST.get('next')
    if next_url and next_url.startswith('/'):
        return redirect(next_url)
    return redirect('dashboard:admin')


@login_required
def unblock_user(request, user_id):
    if not _is_admin(request.user):
        messages.error(request, 'Only administrators can unblock users.')
        return redirect('dashboard:home')

    if request.method == 'POST':
        target_user = get_object_or_404(User, id=user_id)
        target_user.is_blocked = False
        target_user.block_reason = ''
        target_user.blocked_at = None
        target_user.save()
        Notification.objects.create(
            user=target_user,
            message="Your account has been unblocked by an administrator. Full access has been restored.",
            link="/dashboard/"
        )
        messages.success(request, f"User '@{target_user.username}' has been unblocked.")

    next_url = request.POST.get('next')
    if next_url and next_url.startswith('/'):
        return redirect(next_url)
    return redirect('dashboard:admin')


@login_required
def verify_teacher(request, user_id):
    if not _is_admin(request.user):
        messages.error(request, 'Only administrators can verify instructors.')
        return redirect('dashboard:home')

    if request.method == 'POST':
        teacher_user = get_object_or_404(User, id=user_id, role='teacher')
        profile, _ = TeacherProfile.objects.get_or_create(user=teacher_user)
        profile.is_verified = True
        profile.verified_at = timezone.now()
        profile.save()
        Notification.objects.create(
            user=teacher_user,
            message="Your instructor account has been verified by an administrator! You are now authorized to create and manage courses.",
            link="/courses/my-courses/"
        )
        messages.success(request, f"Instructor '{teacher_user.get_full_name() or teacher_user.username}' has been successfully verified.")

    next_url = request.POST.get('next')
    if next_url and next_url.startswith('/'):
        return redirect(next_url)
    return redirect('dashboard:admin')


@login_required
def unverify_teacher(request, user_id):
    if not _is_admin(request.user):
        messages.error(request, 'Only administrators can revoke verification.')
        return redirect('dashboard:home')

    if request.method == 'POST':
        teacher_user = get_object_or_404(User, id=user_id, role='teacher')
        profile = getattr(teacher_user, 'teacher_profile', None)
        if profile:
            profile.is_verified = False
            profile.save()
            messages.info(request, f"Verification revoked for instructor '{teacher_user.username}'.")

    next_url = request.POST.get('next')
    if next_url and next_url.startswith('/'):
        return redirect(next_url)
    return redirect('dashboard:admin')


@login_required
def approve_course(request, course_id):
    if not _is_admin(request.user):
        messages.error(request, 'Only administrators can approve courses.')
        return redirect('dashboard:home')

    if request.method == 'POST':
        course = get_object_or_404(Course, id=course_id)
        course.is_approved = True
        course.is_published = True
        course.approved_by = request.user
        course.approved_at = timezone.now()
        course.save()
        Notification.objects.create(
            user=course.teacher,
            message=f"Your course '{course.title}' has been approved by the administrator and is now live for students!",
            link=f"/courses/{course.slug}/"
        )
        messages.success(request, f"Course '{course.title}' is now approved and live to public!")

    next_url = request.POST.get('next')
    if next_url and next_url.startswith('/'):
        return redirect(next_url)
    return redirect('dashboard:admin')


@login_required
def reject_course(request, course_id):
    if not _is_admin(request.user):
        messages.error(request, 'Only administrators can reject courses.')
        return redirect('dashboard:home')

    if request.method == 'POST':
        course = get_object_or_404(Course, id=course_id)
        course.is_approved = False
        course.save()
        Notification.objects.create(
            user=course.teacher,
            message=f"Your course '{course.title}' was reviewed by an administrator and marked unapproved. Please update the curriculum.",
            link=f"/courses/{course.slug}/"
        )
        messages.info(request, f"Course '{course.title}' marked unapproved.")

    next_url = request.POST.get('next')
    if next_url and next_url.startswith('/'):
        return redirect(next_url)
    return redirect('dashboard:admin')


@login_required
def delete_course(request, course_id):
    if not _is_admin(request.user):
        messages.error(request, 'Only administrators can delete courses.')
        return redirect('dashboard:home')

    if request.method == 'POST':
        course = get_object_or_404(Course, id=course_id)
        course_title = course.title
        course_teacher = course.teacher
        course.delete()
        Notification.objects.create(
            user=course_teacher,
            message=f"Your course '{course_title}' was deleted by an administrator.",
            link="/courses/my-courses/"
        )
        messages.success(request, f"Course '{course_title}' has been permanently deleted.")

    next_url = request.POST.get('next')
    if next_url and next_url.startswith('/'):
        return redirect(next_url)
    return redirect('dashboard:admin')
