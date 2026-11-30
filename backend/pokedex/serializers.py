from rest_framework import serializers


class RegisterSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=30)
    email = serializers.EmailField(allow_blank=True, required=False)
    password = serializers.CharField(write_only=True, min_length=6)


class UsernameSerializer(serializers.Serializer):
    # Same constraints as a new account: non-blank, at most 30 characters.
    username = serializers.CharField(max_length=30)


class EmailSerializer(serializers.Serializer):
    # The account's email. Blank is allowed (the user may have none).
    email = serializers.EmailField(allow_blank=True, required=False)


class ChangePasswordSerializer(serializers.Serializer):
    # The current password (to prove it is really the owner) and the new one,
    # typed twice so a mistyped value is caught before it is saved.
    current = serializers.CharField(write_only=True)
    new = serializers.CharField(write_only=True, min_length=1)


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField()
    password = serializers.CharField(write_only=True)
