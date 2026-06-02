#!/bin/bash
# Purplle Store Intelligence — Pipeline Runner
# Usage:
#   ./run.sh --simulate          Run simulation mode (no video required)
#   ./run.sh --video PATH        Process video file(s)
#   ./run.sh --ingest             Ingest events.jsonl into API

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
OUTPUT_DIR="$SCRIPT_DIR/output"
EVENTS_FILE="$OUTPUT_DIR/events.jsonl"
API_URL="${API_URL:-http://localhost:8000}"

mkdir -p "$OUTPUT_DIR"

usage() {
    echo "Usage: $0 [OPTIONS]"
    echo ""
    echo "Options:"
    echo "  --simulate       Generate synthetic events (no video required)"
    echo "  --video PATH     Process video file(s) with YOLOv8"
    echo "  --ingest         Ingest events.jsonl into the API"
    echo "  --all            Run simulation + ingest"
    echo "  -h, --help       Show this help message"
    exit 0
}

simulate() {
    echo "🎬 Running event simulation..."
    cd "$PROJECT_DIR"
    python -m pipeline.simulate
    echo ""
    echo "✅ Simulation complete. Events written to $EVENTS_FILE"
}

ingest() {
    echo "📤 Ingesting events into API at $API_URL..."
    
    if [ ! -f "$EVENTS_FILE" ]; then
        echo "❌ No events file found at $EVENTS_FILE"
        echo "   Run --simulate first to generate events."
        exit 1
    fi
    
    # Read events and batch them (500 per batch)
    TOTAL=$(wc -l < "$EVENTS_FILE")
    echo "   Total events: $TOTAL"
    
    BATCH_SIZE=500
    BATCH_NUM=0
    ACCEPTED=0
    REJECTED=0
    
    # Create temp file for batch
    BATCH_FILE=$(mktemp)
    trap "rm -f $BATCH_FILE" EXIT
    
    CURRENT_BATCH=""
    COUNT=0
    
    while IFS= read -r line; do
        if [ -z "$CURRENT_BATCH" ]; then
            CURRENT_BATCH="$line"
        else
            CURRENT_BATCH="$CURRENT_BATCH,$line"
        fi
        COUNT=$((COUNT + 1))
        
        if [ $COUNT -ge $BATCH_SIZE ]; then
            BATCH_NUM=$((BATCH_NUM + 1))
            PAYLOAD="{\"events\":[$CURRENT_BATCH]}"
            
            RESPONSE=$(curl -s -X POST "$API_URL/events/ingest" \
                -H "Content-Type: application/json" \
                -d "$PAYLOAD" 2>/dev/null || echo '{"accepted":0,"rejected":0}')
            
            BATCH_ACCEPTED=$(echo "$RESPONSE" | python -c "import sys,json; print(json.load(sys.stdin).get('accepted',0))" 2>/dev/null || echo 0)
            BATCH_REJECTED=$(echo "$RESPONSE" | python -c "import sys,json; print(json.load(sys.stdin).get('rejected',0))" 2>/dev/null || echo 0)
            ACCEPTED=$((ACCEPTED + BATCH_ACCEPTED))
            REJECTED=$((REJECTED + BATCH_REJECTED))
            
            echo "   Batch $BATCH_NUM: accepted=$BATCH_ACCEPTED, rejected=$BATCH_REJECTED"
            
            CURRENT_BATCH=""
            COUNT=0
        fi
    done < "$EVENTS_FILE"
    
    # Send remaining events
    if [ $COUNT -gt 0 ]; then
        BATCH_NUM=$((BATCH_NUM + 1))
        PAYLOAD="{\"events\":[$CURRENT_BATCH]}"
        
        RESPONSE=$(curl -s -X POST "$API_URL/events/ingest" \
            -H "Content-Type: application/json" \
            -d "$PAYLOAD" 2>/dev/null || echo '{"accepted":0,"rejected":0}')
        
        BATCH_ACCEPTED=$(echo "$RESPONSE" | python -c "import sys,json; print(json.load(sys.stdin).get('accepted',0))" 2>/dev/null || echo 0)
        BATCH_REJECTED=$(echo "$RESPONSE" | python -c "import sys,json; print(json.load(sys.stdin).get('rejected',0))" 2>/dev/null || echo 0)
        ACCEPTED=$((ACCEPTED + BATCH_ACCEPTED))
        REJECTED=$((REJECTED + BATCH_REJECTED))
        
        echo "   Batch $BATCH_NUM: accepted=$BATCH_ACCEPTED, rejected=$BATCH_REJECTED"
    fi
    
    echo ""
    echo "✅ Ingestion complete: $ACCEPTED accepted, $REJECTED rejected"
}

# Parse arguments
if [ $# -eq 0 ]; then
    usage
fi

while [ $# -gt 0 ]; do
    case "$1" in
        --simulate)
            simulate
            shift
            ;;
        --video)
            echo "🎥 Video processing mode"
            echo "   Processing: $2"
            cd "$PROJECT_DIR"
            python -c "
from pipeline.detect import PersonDetector, VideoProcessor
detector = PersonDetector()
processor = VideoProcessor(detector)
processor.process_video('$2')
"
            shift 2
            ;;
        --ingest)
            ingest
            shift
            ;;
        --all)
            simulate
            echo ""
            ingest
            shift
            ;;
        -h|--help)
            usage
            ;;
        *)
            echo "Unknown option: $1"
            usage
            ;;
    esac
done
