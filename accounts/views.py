from django.contrib.auth.views import LoginView, LogoutView


class SignInView(LoginView):
    template_name = "accounts/login.html"

    def post(self, request, *args, **kwargs):
        from .limits import allowed
        from django.http import HttpResponse

        if not allowed(request, "login", request.POST.get("username", "")):
            return HttpResponse("Попробуйте войти позже.", status=429)
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        response = super().form_valid(form)
        response.status_code = 303
        return response

    def form_invalid(self, form):
        response = super().form_invalid(form)
        response.status_code = 422
        return response


class SignOutView(LogoutView):
    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        response.status_code = 303
        return response
