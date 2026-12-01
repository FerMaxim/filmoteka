import uuid
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models.functions import Now


class User(AbstractUser):
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)

    class Meta(AbstractUser.Meta):
        db_table = "auth_user"


class MailIdentity(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(unique=True)
    user = models.OneToOneField(User, null=True, on_delete=models.CASCADE)
    nonce = models.UUIDField(default=uuid.uuid4)
    registration_issued_at = models.DateTimeField(db_default=Now())

    class Meta:
        indexes = [
            models.Index(
                fields=["registration_issued_at", "id"],
                condition=models.Q(user__isnull=True),
                name="mail_identity_unconfirmed_age",
            )
        ]


class RequestWindow(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    expires = models.DateTimeField(db_index=True)
    count = models.PositiveIntegerField(default=0)


class MailRequest(models.Model):
    email = models.EmailField()
    mode = models.CharField(max_length=8)
    next_path = models.TextField()
    origin = models.URLField(max_length=300)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    change_nonce = models.UUIDField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0, db_default=0)
    next_attempt_at = models.DateTimeField(null=True, db_index=True)


class EmailChange(models.Model):
    user = models.OneToOneField(User, primary_key=True, on_delete=models.CASCADE)
    email = models.EmailField()
    nonce = models.UUIDField(default=uuid.uuid4, unique=True)
    password_stamp = models.CharField(max_length=64)
    expires_at = models.DateTimeField(db_index=True)


class Profile(models.Model):
    user = models.OneToOneField(User, primary_key=True, on_delete=models.CASCADE)
    display_name = models.CharField(max_length=60)
    public_enabled = models.BooleanField(default=False)


class ProfileImage(models.Model):
    class Kind(models.TextChoices):
        AVATAR = "avatar", "Аватар"
        BACKGROUND = "background", "Фон"

    profile = models.ForeignKey(
        Profile, on_delete=models.CASCADE, related_name="images"
    )
    kind = models.CharField(max_length=10, choices=Kind.choices)
    contents = models.BinaryField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("profile", "kind"), name="profile_image_kind_unique"
            ),
            models.CheckConstraint(
                condition=models.Q(kind__in=("avatar", "background")),
                name="profile_image_kind_valid",
            ),
        ]
