from django.test import TestCase
from django.urls import reverse
from apps.accounts.models import User

class AccountsTests(TestCase):
    def test_registration(self):
        response = self.client.post(reverse('accounts:register'), {
            'username': 'newstudent',
            'email': 'newstudent@test.com',
            'role': 'student',
            'password1': 'ComplexPass123!',
            'password2': 'ComplexPass123!',
        })
        # Redirects to dashboard after successful registration
        self.assertEqual(response.status_code, 302)
        self.assertTrue(User.objects.filter(username='newstudent').exists())
        user = User.objects.get(username='newstudent')
        self.assertTrue(user.is_student)
        self.assertTrue(hasattr(user, 'student_profile'))

    def test_login(self):
        User.objects.create_user(username='logintest', email='login@test.com', password='password123', role='student')
        response = self.client.post(reverse('accounts:login'), {
            'username': 'logintest',
            'password': 'password123',
        })
        self.assertEqual(response.status_code, 302)

    def test_admin_moderation_block_unblock_user_details_and_delete_course(self):
        from apps.accounts.models import StudentProfile, TeacherProfile
        from apps.courses.models import Course, Enrollment

        admin_user = User.objects.create_superuser(
            username='admin_mod', email='adminmod@test.com', password='pass', role=User.Role.ADMIN
        )
        teacher = User.objects.create_user(
            username='teach_mod', email='teachmod@test.com', password='pass',
            first_name='Prof', last_name='Mod', role=User.Role.TEACHER
        )
        TeacherProfile.objects.create(user=teacher, department='Data Science', qualification='PhD', is_verified=True)

        student = User.objects.create_user(
            username='stud_mod', email='studmod@test.com', password='pass',
            first_name='Alice', last_name='Learner', role=User.Role.STUDENT
        )
        StudentProfile.objects.create(user=student, institution='State Univ', class_name='B.Tech 4th Year')

        course = Course.objects.create(
            title='Moderation Test Course',
            description='Course to test admin deletion',
            teacher=teacher,
            is_published=True,
            is_approved=True,
        )

        # 1. Admin panel displays teacher & student details
        self.client.login(username='admin_mod', password='pass')
        admin_res = self.client.get(reverse('dashboard:admin'))
        self.assertEqual(admin_res.status_code, 200)
        admin_html = admin_res.content.decode()
        self.assertIn('Prof Mod', admin_html)
        self.assertIn('Data Science', admin_html)
        self.assertIn('Alice Learner', admin_html)
        self.assertIn('State Univ', admin_html)

        # Admin detail page for teacher and student
        self.assertEqual(self.client.get(reverse('dashboard:admin_user_detail', args=[teacher.id])).status_code, 200)
        self.assertEqual(self.client.get(reverse('dashboard:admin_user_detail', args=[student.id])).status_code, 200)

        # 2. Admin blocks student with reason
        self.client.post(reverse('dashboard:block_user', args=[student.id]), {
            'block_reason': 'Plagiarism in assignment',
        })
        student.refresh_from_db()
        self.assertTrue(student.is_blocked)
        self.assertEqual(student.block_reason, 'Plagiarism in assignment')

        # Blocked student sees block reason on student site and cannot enroll
        self.client.login(username='stud_mod', password='pass')
        stud_dash = self.client.get(reverse('dashboard:student')).content.decode()
        self.assertIn('Your Account Is Blocked by Administrator', stud_dash)
        self.assertIn('Plagiarism in assignment', stud_dash)

        self.client.post(reverse('courses:enroll', args=[course.slug]))
        self.assertFalse(Enrollment.objects.filter(student=student, course=course).exists())

        # 3. Admin blocks teacher with reason
        self.client.login(username='admin_mod', password='pass')
        self.client.post(reverse('dashboard:block_user', args=[teacher.id]), {
            'block_reason': 'Unverified course materials',
        })
        teacher.refresh_from_db()
        self.assertTrue(teacher.is_blocked)
        self.assertEqual(teacher.block_reason, 'Unverified course materials')

        # Blocked teacher sees block reason on teacher site and cannot create courses
        self.client.login(username='teach_mod', password='pass')
        teach_dash = self.client.get(reverse('dashboard:teacher')).content.decode()
        self.assertIn('Your Account Is Blocked by Administrator', teach_dash)
        self.assertIn('Unverified course materials', teach_dash)

        create_res = self.client.get(reverse('courses:create'))
        self.assertEqual(create_res.status_code, 302)

        # Non-admin cannot delete course
        del_forbidden = self.client.post(reverse('dashboard:delete_course', args=[course.id]))
        self.assertEqual(del_forbidden.status_code, 302)
        self.assertTrue(Course.objects.filter(id=course.id).exists())

        # 4. Admin unblocks student & teacher, and deletes course
        self.client.login(username='admin_mod', password='pass')
        self.client.post(reverse('dashboard:unblock_user', args=[student.id]))
        self.client.post(reverse('dashboard:unblock_user', args=[teacher.id]))
        student.refresh_from_db()
        teacher.refresh_from_db()
        self.assertFalse(student.is_blocked)
        self.assertEqual(student.block_reason, '')
        self.assertFalse(teacher.is_blocked)
        self.assertEqual(teacher.block_reason, '')

        del_res = self.client.post(reverse('dashboard:delete_course', args=[course.id]))
        self.assertEqual(del_res.status_code, 302)
        self.assertFalse(Course.objects.filter(id=course.id).exists())
