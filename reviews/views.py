from django.shortcuts import render
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.conf import settings
import csv
import io
from datetime import datetime
from .models import Review
from onboard.models import UserData
import requests
import json

@csrf_exempt
@require_POST
def upload_csv(request):
    """Handle CSV upload and process reviews"""
    if 'file' not in request.FILES:
        return JsonResponse({'error': 'No file provided'}, status=400)
    
    csv_file = request.FILES['file']
    
    # Get user_data from request (assuming user is authenticated)
    user_id = request.POST.get('user_id')
    if not user_id:
        return JsonResponse({'error': 'User ID required'}, status=400)
    
    try:
        user_data = UserData.objects.get(user_id=user_id)
    except UserData.DoesNotExist:
        return JsonResponse({'error': 'User data not found'}, status=404)
    
    # Parse CSV
    decoded_file = csv_file.read().decode('utf-8')
    io_string = io.StringIO(decoded_file)
    reader = csv.DictReader(io_string)
    
    reviews_created = 0
    errors = []
    
    for row in reader:
        try:
            review = Review.objects.create(
                user_data=user_data,
                review_id=f"csv_{reviews_created}_{datetime.now().timestamp()}",
                date=datetime.now(),
                rating=float(row.get('rating', 0)) if row.get('rating') else None,
                source='csv_upload',
                review=row.get('review', ''),
                title=row.get('title', ''),
                username=row.get('username', ''),
                url=row.get('url', ''),
                language=row.get('language', 'en'),
                sentiment=None,  # Will be processed by Ollama
                category=None
            )
            reviews_created += 1
        except Exception as e:
            errors.append(f"Row {reviews_created}: {str(e)}")
    
    return JsonResponse({
        'success': True,
        'reviews_created': reviews_created,
        'errors': errors
    })

def analyze_with_ollama(text):
    """Use Ollama API for sentiment analysis"""
    try:
        response = requests.post(
            'http://localhost:11434/api/generate',
            json={
                'model': 'qwen3:8b',
                'prompt': f"""Analyze this product review and classify it:

Review: "{text}"

Provide your analysis in this exact JSON format:
{{"sentiment": "positive/negative/neutral", "category": "pricing/ui_ux/performance/customer_service/features/quality/bug/security/privacy/accessibility/compatibility/documentation/installation/update/other", "reasoning": "brief explanation of why this sentiment and category were chosen", "suggestion": "specific actionable suggestion for improvement if negative, or what to maintain if positive"}}

Be specific and accurate in your classification.""",
                'stream': False
            }
        )
        result = response.json()
        response_text = result.get('response', '')
        
        print(f"Ollama raw response: {response_text[:200]}...")
        
        # Try to parse JSON from response
        try:
            # Extract JSON from response text
            import re
            json_match = re.search(r'\{[^}]+\}', response_text, re.DOTALL)
            if json_match:
                analysis = json.loads(json_match.group())
                return {
                    'sentiment': analysis.get('sentiment', 'neutral'),
                    'category': analysis.get('category', 'other'),
                    'reasoning': analysis.get('reasoning', ''),
                    'suggestion': analysis.get('suggestion', '')
                }
        except Exception as e:
            print(f"JSON parsing error: {e}")
        
        # Fallback: keyword-based classification with reasoning
        text_lower = text.lower()
        
        # Sentiment
        if any(word in text_lower for word in ['good', 'great', 'excellent', 'amazing', 'love', 'best', 'perfect', 'awesome']):
            sentiment = 'positive'
            reasoning = 'Review contains positive keywords indicating satisfaction'
            suggestion = 'Continue maintaining the positive aspects mentioned'
        elif any(word in text_lower for word in ['bad', 'terrible', 'awful', 'hate', 'worst', 'poor', 'crash', 'bug', 'slow']):
            sentiment = 'negative'
            reasoning = 'Review contains negative keywords indicating dissatisfaction'
            suggestion = 'Address the specific issues mentioned in the review'
        else:
            sentiment = 'neutral'
            reasoning = 'Review contains mixed or neutral language'
            suggestion = 'Consider feedback for potential improvements'
        
        # Category
        if any(word in text_lower for word in ['price', 'cost', 'expensive', 'cheap', 'worth']):
            category = 'pricing'
        elif any(word in text_lower for word in ['ui', 'interface', 'design', 'layout', 'look']):
            category = 'ui_ux'
        elif any(word in text_lower for word in ['fast', 'slow', 'performance', 'speed', 'lag']):
            category = 'performance'
        elif any(word in text_lower for word in ['service', 'support', 'help', 'response']):
            category = 'customer_service'
        elif any(word in text_lower for word in ['feature', 'functionality', 'option']):
            category = 'features'
        elif any(word in text_lower for word in ['bug', 'crash', 'error', 'glitch']):
            category = 'bug'
        else:
            category = 'other'
        
        return {
            'sentiment': sentiment,
            'category': category,
            'reasoning': reasoning,
            'suggestion': suggestion
        }
        
    except Exception as e:
        print(f"Ollama error: {e}")
        return {
            'sentiment': 'neutral',
            'category': 'other',
            'reasoning': 'Analysis failed due to error',
            'suggestion': 'Manual review required'
        }

@csrf_exempt
@require_POST
def analyze_reviews(request):
    """Analyze reviews using Ollama"""
    user_id = request.POST.get('user_id')
    if not user_id:
        return JsonResponse({'error': 'User ID required'}, status=400)
    
    try:
        user_data = UserData.objects.get(user_id=user_id)
    except UserData.DoesNotExist:
        return JsonResponse({'error': 'User data not found'}, status=404)
    
    # Get reviews without sentiment from CSV upload only
    reviews = Review.objects.filter(user_data=user_data, sentiment__isnull=True, source='csv_upload')
    total = reviews.count()
    
    print(f"Starting analysis of {total} reviews using Ollama...")
    
    analyzed_count = 0
    results = []
    
    for i, review in enumerate(reviews, 1):
        print(f"Analyzing review {i}/{total}: {review.review[:50]}...")
        analysis = analyze_with_ollama(review.review)
        review.sentiment = analysis['sentiment']
        review.category = analysis['category']
        review.particular_issue = analysis.get('reasoning', '')
        review.summary = analysis.get('suggestion', '')
        review.save()
        analyzed_count += 1
        print(f"  -> Sentiment: {analysis['sentiment']}, Category: {analysis['category']}")
        print(f"  -> Reasoning: {analysis.get('reasoning', '')[:100]}...")
        print(f"  -> Suggestion: {analysis.get('suggestion', '')[:100]}...")
        results.append({
            'review_id': review.review_id,
            'sentiment': analysis['sentiment'],
            'category': analysis['category'],
            'reasoning': analysis.get('reasoning', ''),
            'suggestion': analysis.get('suggestion', '')
        })
    
    print(f"Analysis complete. Analyzed {analyzed_count} reviews.")
    
    return JsonResponse({
        'success': True,
        'analyzed_count': analyzed_count,
        'results': results
    })

@csrf_exempt
@require_POST
def chat_with_reviews(request):
    """Chat with the uploaded reviews using Ollama"""
    user_id = request.POST.get('user_id')
    question = request.POST.get('question')
    
    if not user_id:
        return JsonResponse({'error': 'User ID required'}, status=400)
    if not question:
        return JsonResponse({'error': 'Question required'}, status=400)
    
    try:
        user_data = UserData.objects.get(user_id=user_id)
    except UserData.DoesNotExist:
        return JsonResponse({'error': 'User data not found'}, status=404)
    
    # Get CSV uploaded reviews
    reviews = Review.objects.filter(user_data=user_data, source='csv_upload')
    
    if not reviews.exists():
        return JsonResponse({'error': 'No CSV reviews found'}, status=404)
    
    # Build context from reviews
    reviews_text = "\n".join([
        f"Review: {r.review}\nSentiment: {r.sentiment}\nCategory: {r.category}\nSuggestion: {r.summary}"
        for r in reviews[:20]  # Limit to 20 reviews for context
    ])
    
    try:
        response = requests.post(
            'http://localhost:11434/api/generate',
            json={
                'model': 'qwen3:8b',
                'prompt': f"""You are a helpful assistant analyzing product reviews. Based on the following reviews, answer the user's question.

Reviews:
{reviews_text}

User Question: {question}

Provide a helpful, specific answer based on the reviews above.""",
                'stream': False
            }
        )
        result = response.json()
        answer = result.get('response', 'Sorry, I could not generate a response.')
        
        return JsonResponse({
            'success': True,
            'answer': answer
        })
        
    except Exception as e:
        return JsonResponse({
            'error': str(e)
        }, status=500)

# Create your views here.
