import os
import sqlite3
import uuid
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, g
import logging

# Configure logging
logging.basicConfig(level=logging.DEBUG)

app = Flask(__name__)
app.secret_key = os.environ.get("SESSION_SECRET", "dev-secret-key-change-in-production")

# Database configuration
DATABASE = 'survey_app.db'

def get_db():
    """Get database connection"""
    db = getattr(g, '_database', None)
    if db is None:
        db = g._database = sqlite3.connect(DATABASE)
        db.row_factory = sqlite3.Row
    return db

@app.teardown_appcontext
def close_db(exception):
    """Close database connection"""
    db = getattr(g, '_database', None)
    if db is not None:
        db.close()

def init_db():
    """Initialize database with required tables"""
    with app.app_context():
        db = get_db()
        db.executescript('''
            CREATE TABLE IF NOT EXISTS surveys (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                description TEXT,
                created_at TEXT NOT NULL
            );
            
            CREATE TABLE IF NOT EXISTS questions (
                id TEXT PRIMARY KEY,
                survey_id TEXT NOT NULL,
                title TEXT NOT NULL,
                type TEXT NOT NULL,
                required INTEGER DEFAULT 0,
                options TEXT,
                FOREIGN KEY (survey_id) REFERENCES surveys (id) ON DELETE CASCADE
            );
            
            CREATE TABLE IF NOT EXISTS responses (
                id TEXT PRIMARY KEY,
                survey_id TEXT NOT NULL,
                submitted_at TEXT NOT NULL,
                FOREIGN KEY (survey_id) REFERENCES surveys (id) ON DELETE CASCADE
            );
            
            CREATE TABLE IF NOT EXISTS answers (
                id TEXT PRIMARY KEY,
                response_id TEXT NOT NULL,
                question_id TEXT NOT NULL,
                answer TEXT,
                FOREIGN KEY (response_id) REFERENCES responses (id) ON DELETE CASCADE,
                FOREIGN KEY (question_id) REFERENCES questions (id) ON DELETE CASCADE
            );
        ''')
        db.commit()

# Initialize database on startup
init_db()

# Helper functions for database operations
def get_all_surveys():
    """Get all surveys from database"""
    db = get_db()
    surveys = db.execute('''
        SELECT s.*, COUNT(r.id) as response_count 
        FROM surveys s 
        LEFT JOIN responses r ON s.id = r.survey_id 
        GROUP BY s.id 
        ORDER BY s.created_at DESC
    ''').fetchall()
    return [dict(survey) for survey in surveys]

def get_survey_by_id(survey_id):
    """Get survey by ID with questions"""
    db = get_db()
    survey = db.execute('SELECT * FROM surveys WHERE id = ?', (survey_id,)).fetchone()
    if not survey:
        return None
    
    survey_dict = dict(survey)
    questions = db.execute('SELECT * FROM questions WHERE survey_id = ? ORDER BY rowid', (survey_id,)).fetchall()
    survey_dict['questions'] = []
    
    for question in questions:
        question_dict = dict(question)
        if question_dict['options']:
            question_dict['options'] = question_dict['options'].split('|')
        else:
            question_dict['options'] = []
        survey_dict['questions'].append(question_dict)
    
    return survey_dict

def save_survey_to_db(survey_data):
    """Save survey and questions to database"""
    db = get_db()
    
    # Insert survey
    db.execute('''
        INSERT INTO surveys (id, title, description, created_at) 
        VALUES (?, ?, ?, ?)
    ''', (survey_data['id'], survey_data['title'], survey_data['description'], survey_data['created_at']))
    
    # Insert questions
    for question in survey_data['questions']:
        options_str = '|'.join(question.get('options', [])) if question.get('options') else ''
        db.execute('''
            INSERT INTO questions (id, survey_id, title, type, required, options) 
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (question['id'], survey_data['id'], question['title'], question['type'], 
              1 if question['required'] else 0, options_str))
    
    db.commit()

def update_survey_in_db(survey_id, survey_data):
    """Update survey and questions in database"""
    db = get_db()
    
    # Update survey
    db.execute('''
        UPDATE surveys SET title = ?, description = ? WHERE id = ?
    ''', (survey_data['title'], survey_data['description'], survey_id))
    
    # Delete existing questions
    db.execute('DELETE FROM questions WHERE survey_id = ?', (survey_id,))
    
    # Insert new questions
    for question in survey_data['questions']:
        options_str = '|'.join(question.get('options', [])) if question.get('options') else ''
        db.execute('''
            INSERT INTO questions (id, survey_id, title, type, required, options) 
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (question['id'], survey_id, question['title'], question['type'], 
              1 if question['required'] else 0, options_str))
    
    db.commit()

def save_response_to_db(survey_id, response_data):
    """Save response and answers to database"""
    db = get_db()
    
    # Insert response
    db.execute('''
        INSERT INTO responses (id, survey_id, submitted_at) 
        VALUES (?, ?, ?)
    ''', (response_data['id'], survey_id, response_data['submitted_at']))
    
    # Insert answers
    for question_id, answer in response_data['answers'].items():
        answer_id = str(uuid.uuid4())
        db.execute('''
            INSERT INTO answers (id, response_id, question_id, answer) 
            VALUES (?, ?, ?, ?)
        ''', (answer_id, response_data['id'], question_id, answer))
    
    db.commit()

def get_survey_responses(survey_id):
    """Get all responses for a survey"""
    db = get_db()
    responses = db.execute('''
        SELECT r.*, a.question_id, a.answer 
        FROM responses r 
        LEFT JOIN answers a ON r.id = a.response_id 
        WHERE r.survey_id = ? 
        ORDER BY r.submitted_at DESC
    ''', (survey_id,)).fetchall()
    
    # Group answers by response
    response_dict = {}
    for row in responses:
        response_id = row['id']
        if response_id not in response_dict:
            response_dict[response_id] = {
                'id': row['id'],
                'submitted_at': row['submitted_at'],
                'answers': {}
            }
        if row['question_id']:
            response_dict[response_id]['answers'][row['question_id']] = row['answer']
    
    return list(response_dict.values())

def delete_survey_from_db(survey_id):
    """Delete survey and all related data from database"""
    db = get_db()
    db.execute('DELETE FROM surveys WHERE id = ?', (survey_id,))
    db.commit()

# Routes
@app.route('/')
def homepage():
    surveys = get_all_surveys()
    return render_template('homepage.html', surveys=surveys)

@app.route('/survey')
@app.route('/survey/<survey_id>')
def survey_page(survey_id=None):
    action = request.args.get('action', 'create')
    
    if survey_id and action == 'edit':
        survey = get_survey_by_id(survey_id)
        if not survey:
            flash('Survey not found.', 'error')
            return redirect(url_for('homepage'))
        return render_template('survey_page.html', survey=survey)
    elif survey_id:
        # Taking survey
        survey = get_survey_by_id(survey_id)
        if not survey:
            flash('Survey not found.', 'error')
            return redirect(url_for('homepage'))
        return render_template('survey_page.html', survey=survey, taking_survey=True)
    else:
        # Create new survey
        return render_template('survey_page.html')

@app.route('/save_survey', methods=['POST'])
def save_survey():
    try:
        survey_id = str(uuid.uuid4())
        survey_data = {
            'id': survey_id,
            'title': request.form.get('title'),
            'description': request.form.get('description'),
            'created_at': datetime.now().isoformat(),
            'questions': []
        }
        
        # Process questions
        question_titles = request.form.getlist('question_title[]')
        question_types = request.form.getlist('question_type[]')
        question_required = request.form.getlist('question_required[]')
        
        for i, title in enumerate(question_titles):
            if title.strip():  # Only add non-empty questions
                question = {
                    'id': str(uuid.uuid4()),
                    'title': title,
                    'type': question_types[i],
                    'required': str(i) in question_required
                }
                
                # Add options for multiple choice questions
                if question_types[i] == 'multiple_choice':
                    options_key = f'question_options_{i}[]'
                    options = request.form.getlist(options_key)
                    question['options'] = [opt.strip() for opt in options if opt.strip()]
                
                survey_data['questions'].append(question)
        
        save_survey_to_db(survey_data)
        
        flash('Survey created successfully!', 'success')
        return redirect(url_for('dashboard', survey_id=survey_id))
        
    except Exception as e:
        app.logger.error(f"Error saving survey: {str(e)}")
        flash('Error creating survey. Please try again.', 'error')
        return redirect(url_for('survey_page'))

@app.route('/dashboard/<survey_id>')
def dashboard(survey_id):
    survey = get_survey_by_id(survey_id)
    
    if not survey:
        flash('Survey not found.', 'error')
        return redirect(url_for('homepage'))
    
    responses = get_survey_responses(survey_id)
    response_count = len(responses)
    
    return render_template('dashboard.html', survey=survey, response_count=response_count)

@app.route('/update_survey/<survey_id>', methods=['POST'])
def update_survey(survey_id):
    try:
        survey = get_survey_by_id(survey_id)
        
        if not survey:
            flash('Survey not found.', 'error')
            return redirect(url_for('homepage'))
        
        survey_data = {
            'title': request.form.get('title'),
            'description': request.form.get('description'),
            'questions': []
        }
        
        # Process questions (same logic as save_survey)
        question_titles = request.form.getlist('question_title[]')
        question_types = request.form.getlist('question_type[]')
        question_required = request.form.getlist('question_required[]')
        
        for i, title in enumerate(question_titles):
            if title.strip():
                question = {
                    'id': str(uuid.uuid4()),
                    'title': title,
                    'type': question_types[i],
                    'required': str(i) in question_required
                }
                
                if question_types[i] == 'multiple_choice':
                    options_key = f'question_options_{i}[]'
                    options = request.form.getlist(options_key)
                    question['options'] = [opt.strip() for opt in options if opt.strip()]
                
                survey_data['questions'].append(question)
        
        update_survey_in_db(survey_id, survey_data)
        
        flash('Survey updated successfully!', 'success')
        return redirect(url_for('dashboard', survey_id=survey_id))
        
    except Exception as e:
        app.logger.error(f"Error updating survey: {str(e)}")
        flash('Error updating survey. Please try again.', 'error')
        return redirect(url_for('survey_page', survey_id=survey_id))

# Redirect old routes for compatibility
@app.route('/take_survey/<survey_id>')
def take_survey(survey_id):
    return redirect(url_for('survey_page', survey_id=survey_id))

@app.route('/submit_response/<survey_id>', methods=['POST'])
def submit_response(survey_id):
    try:
        survey = get_survey_by_id(survey_id)
        
        if not survey:
            flash('Survey not found.', 'error')
            return redirect(url_for('homepage'))
        
        response_data = {
            'id': str(uuid.uuid4()),
            'submitted_at': datetime.now().isoformat(),
            'answers': {}
        }
        
        # Validate and collect answers
        for question in survey['questions']:
            question_id = question['id']
            answer = request.form.get(f'question_{question_id}')
            
            if question['required'] and (not answer or answer.strip() == ''):
                flash(f'Please answer the required question: {question["title"]}', 'error')
                return redirect(url_for('survey_page', survey_id=survey_id))
            
            response_data['answers'][question_id] = answer
        
        save_response_to_db(survey_id, response_data)
        
        flash('Thank you for your response!', 'success')
        return redirect(url_for('survey_page', survey_id=survey_id))
        
    except Exception as e:
        app.logger.error(f"Error submitting response: {str(e)}")
        flash('Error submitting response. Please try again.', 'error')
        return redirect(url_for('survey_page', survey_id=survey_id))

@app.route('/results/<survey_id>')
def results(survey_id):
    survey = get_survey_by_id(survey_id)
    
    if not survey:
        flash('Survey not found.', 'error')
        return redirect(url_for('homepage'))
    
    responses = get_survey_responses(survey_id)
    
    # Prepare analytics data
    analytics = {}
    for question in survey['questions']:
        question_id = question['id']
        question_data = {
            'question': question,
            'responses': []
        }
        
        for response in responses:
            answer = response['answers'].get(question_id, '')
            if answer:
                question_data['responses'].append(answer)
        
        # Calculate statistics based on question type
        if question['type'] == 'multiple_choice':
            # Count occurrences of each option
            option_counts = {}
            for option in question.get('options', []):
                option_counts[option] = 0
            
            for answer in question_data['responses']:
                if answer in option_counts:
                    option_counts[answer] += 1
            
            question_data['statistics'] = option_counts
            
        elif question['type'] == 'rating':
            # Calculate average rating
            ratings = []
            for answer in question_data['responses']:
                try:
                    ratings.append(int(answer))
                except ValueError:
                    continue
            
            if ratings:
                avg_rating = sum(ratings) / len(ratings)
                question_data['statistics'] = {
                    'average': round(avg_rating, 2),
                    'total_responses': len(ratings),
                    'ratings_distribution': {str(i): ratings.count(i) for i in range(1, 6)}
                }
            else:
                question_data['statistics'] = {'average': 0, 'total_responses': 0}
        
        analytics[question_id] = question_data
    
    return render_template('results.html', survey=survey, analytics=analytics, total_responses=len(responses))

@app.route('/delete_survey/<survey_id>', methods=['POST'])
def delete_survey(survey_id):
    try:
        delete_survey_from_db(survey_id)
        flash('Survey deleted successfully!', 'success')
    except Exception as e:
        app.logger.error(f"Error deleting survey: {str(e)}")
        flash('Error deleting survey.', 'error')
    
    return redirect(url_for('homepage'))

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)