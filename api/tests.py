from datetime import timedelta

from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from .models import Article, Comment, Profile, Reply


class CurrentUserTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user(
            email='srv.2019.study@gmail.com',
            first_name='SRV', last_name='2019', role='c',
        )
        cls.other_user = get_user_model().objects.create_user(
            email='other@example.com', first_name='Other', last_name='User',
        )

    def setUp(self):
        self.url = reverse('current-user')

    def authenticate(self, token):
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')

    def test_returns_token_user_and_role(self):
        self.assertEqual(self.url, '/api/auth/user/')
        for role in ('c', 't', 'a'):
            with self.subTest(role=role):
                self.user.role = role
                self.user.save(update_fields=['role'])
                token = AccessToken.for_user(self.user)
                self.authenticate(token)
                response = self.client.get(self.url, {'user_id': self.other_user.pk})
                self.assertEqual(response.status_code, status.HTTP_200_OK)
                self.assertEqual(str(response.data['pk']), str(token['user_id']))
                self.assertEqual(response.data['email'], self.user.email)
                self.assertEqual(response.data['first_name'], self.user.first_name)
                self.assertEqual(response.data['last_name'], self.user.last_name)
                self.assertEqual(response.data['role'], role)

    def test_missing_token_returns_401(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_invalid_token_returns_401(self):
        self.authenticate('invalid-token')
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_expired_token_returns_401(self):
        token = AccessToken.for_user(self.user)
        token.set_exp(lifetime=timedelta(seconds=-1))
        self.authenticate(token)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_refresh_token_returns_401(self):
        self.authenticate(RefreshToken.for_user(self.user))
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_deleted_user_returns_401(self):
        token = AccessToken.for_user(self.other_user)
        self.other_user.delete()
        self.authenticate(token)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_inactive_user_returns_401(self):
        token = AccessToken.for_user(self.user)
        self.user.is_active = False
        self.user.save(update_fields=['is_active'])
        self.authenticate(token)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_endpoint_does_not_create_or_update_users(self):
        self.authenticate(AccessToken.for_user(self.user))
        count = get_user_model().objects.count()
        for method in ('post', 'put', 'patch', 'delete'):
            with self.subTest(method=method):
                response = getattr(self.client, method)(self.url, {'role': 'a'})
                self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)
        self.assertEqual(get_user_model().objects.count(), count)
        self.user.refresh_from_db()
        self.assertEqual(self.user.role, 'c')


class CommentTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user(
            email='commenter@example.com',
            first_name='Comment',
            last_name='Author',
        )
        cls.other_user = get_user_model().objects.create_user(
            email='other-commenter@example.com',
            first_name='Other',
            last_name='Author',
        )
        cls.article = Article.objects.create(
            title='Test article',
            content='Article content',
            image='articles/test.png',
        )

    def setUp(self):
        self.url = reverse('comment-list')
        token = AccessToken.for_user(self.user)
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')

    def test_comments_can_be_read_without_authentication(self):
        comment = Comment.objects.create(
            user=self.user,
            article=self.article,
            text='A comment',
        )
        self.client.credentials()

        list_response = self.client.get(self.url)
        detail_response = self.client.get(
            reverse('comment-detail', args=[comment.pk])
        )

        self.assertEqual(list_response.status_code, status.HTTP_200_OK)
        self.assertEqual(detail_response.status_code, status.HTTP_200_OK)

    def test_comment_creation_requires_authentication(self):
        self.client.credentials()

        response = self.client.post(
            self.url,
            {'article': self.article.pk, 'text': 'A comment'},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_comment_uses_authenticated_user_without_user_id(self):
        response = self.client.post(
            self.url,
            {'article': self.article.pk, 'text': 'A comment'},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        comment = Comment.objects.get()
        self.assertEqual(comment.user, self.user)
        self.assertEqual(response.data['user'], self.user.pk)

    def test_comment_ignores_submitted_user_id(self):
        response = self.client.post(
            self.url,
            {
                'article': self.article.pk,
                'text': 'A comment',
                'user': self.other_user.pk,
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(Comment.objects.get().user, self.user)


class ReplyTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user(
            email='reply-user@example.com',
            first_name='Reply',
            last_name='Author',
        )
        cls.article = Article.objects.create(
            title='Test article',
            content='Article content',
            image='articles/test.png',
        )
        cls.comment = Comment.objects.create(
            user=cls.user,
            article=cls.article,
            text='A comment',
        )
        Profile.objects.create(
            user=cls.user,
            address='Test address',
            phone_number='1234567890',
        )
        cls.reply = Reply.objects.create(
            article=cls.article,
            user=cls.user,
            comment=cls.comment,
            reply='A reply',
        )

    def setUp(self):
        self.url = reverse('reply-list')

    def test_replies_can_be_read_without_authentication(self):
        list_response = self.client.get(self.url)
        detail_response = self.client.get(
            reverse('reply-detail', args=[self.reply.pk])
        )

        self.assertEqual(list_response.status_code, status.HTTP_200_OK)
        self.assertEqual(detail_response.status_code, status.HTTP_200_OK)

    def test_reply_creation_requires_authentication(self):
        response = self.client.post(
            self.url,
            {
                'article': self.article.pk,
                'comment': self.comment.pk,
                'reply': 'Another reply',
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
