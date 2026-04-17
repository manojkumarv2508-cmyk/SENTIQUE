from django.urls import path
from . import views

urlpatterns = [
    path('upload-csv/', views.upload_csv, name='upload_csv'),
    path('analyze-reviews/', views.analyze_reviews, name='analyze_reviews'),
    path('chat/', views.chat_with_reviews, name='chat_with_reviews'),
]
