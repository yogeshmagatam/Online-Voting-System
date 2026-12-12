import datetime
from typing import Dict, List, Optional

_tracker = None

class BehaviorTracker:
    def __init__(self, db):
        self.db = db
        self.enabled = db is not None
        if self.enabled:
            # Access MongoDB collections correctly (Database has no callable get; use bracket or get_collection)
            self.votes = db.get_collection('votes')
            self.vote_attempts = db.get_collection('vote_attempts')
            self.fraud_assessments = db.get_collection('fraud_assessments')
        else:
            self.votes = None
            self.vote_attempts = None
            self.fraud_assessments = None

    def get_recent_votes(self, user_id: str, hours: int = 1) -> int:
        if not self.enabled or self.votes is None:
            return 0
        since = datetime.datetime.utcnow() - datetime.timedelta(hours=hours)
        return self.votes.count_documents({
            'user_id': user_id,
            'timestamp': {'$gte': since}
        })

    def get_voter_history(self, user_id: str, days: int = 30) -> List[Dict]:
        if not self.enabled or self.votes is None:
            return []
        since = datetime.datetime.utcnow() - datetime.timedelta(days=days)
        cursor = self.votes.find({
            'user_id': user_id,
            'timestamp': {'$gte': since}
        }).sort('timestamp', 1)
        return list(cursor)

    def track_vote_attempt(self, user_id: str, session_id: str, vote_attempt_data: Dict, request_data: Dict) -> None:
        if not self.enabled or self.vote_attempts is None:
            return
        doc = {
            'user_id': user_id,
            'session_id': session_id,
            'timestamp': datetime.datetime.utcnow(),
            'vote_attempt': vote_attempt_data,
            'request': request_data
        }
        self.vote_attempts.insert_one(doc)

    def store_fraud_assessment(self, assessment: Dict) -> None:
        if not self.enabled or self.fraud_assessments is None:
            return
        # Add a created_at for sorting
        assessment = dict(assessment)
        assessment['created_at'] = datetime.datetime.utcnow()
        self.fraud_assessments.insert_one(assessment)

    def export_training_data(self, labeled_only: bool = False) -> List[Dict]:
        if not self.enabled or self.vote_attempts is None or self.fraud_assessments is None:
            return []
        # Join vote_attempts with fraud_assessments by voter_id and timestamp proximity
        attempts = list(self.vote_attempts.find().sort('timestamp', 1))
        assessments = list(self.fraud_assessments.find().sort('created_at', 1))
        data: List[Dict] = []
        for a in attempts:
            label = None
            match = next((fa for fa in assessments if fa.get('voter_id') == a.get('user_id')), None)
            if match:
                risk = match.get('risk_level')
                label = 1 if risk == 'high' else (0 if risk in ('low', 'medium') else None)
            if labeled_only and label is None:
                continue
            item: Dict = {
                'user_id': a.get('user_id'),
                'session_id': a.get('session_id'),
                'timestamp': a.get('timestamp'),
                'features': a.get('vote_attempt', {}),
            }
            if label is not None:
                item['fraud_label'] = label
            data.append(item)
        return data

    def get_fraud_assessments(self, risk_level: Optional[str] = None, limit: int = 100) -> List[Dict]:
        if not self.enabled or self.fraud_assessments is None:
            return []
        query = {}
        if risk_level:
            query['risk_level'] = risk_level
        cursor = self.fraud_assessments.find(query).sort('created_at', -1).limit(limit)
        return list(cursor)


def initialize_behavior_tracker(db):
    global _tracker
    _tracker = BehaviorTracker(db)
    return _tracker


def get_behavior_tracker() -> BehaviorTracker:
    global _tracker
    return _tracker if _tracker else BehaviorTracker(None)
