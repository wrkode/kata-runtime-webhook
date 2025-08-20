#!/usr/bin/env python3
"""
Mutating Admission Webhook for adding runtimeClassName: kata to pods and deployments
Excludes specific namespaces from mutation.
"""

import json
import base64
import logging
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs
import ssl
import sys

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Namespaces to exclude from mutation
EXCLUDED_NAMESPACES = {
    'kube-system',
    'confidential-containers-system', 
    'k0s-autopilot',
    'kube-node-lease',
    'kube-public',
    'metallb-system',
    'projectsveltos'
}

class AdmissionWebhookHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        """Handle health check requests"""
        if self.path == '/' or self.path == '/health':
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain')
            self.end_headers()
            self.wfile.write(b'OK')
        else:
            self.send_error(404)

    def do_POST(self):
        """Handle admission review requests"""
        try:
            # Parse the admission review request
            content_length = int(self.headers.get('Content-Length', 0))
            post_data = self.rfile.read(content_length)
            admission_review = json.loads(post_data.decode('utf-8'))
            
            logger.info(f"Received admission review for: {admission_review.get('request', {}).get('kind', {}).get('kind')}")
            
            # Process the request and generate response
            response = self.mutate_resource(admission_review)
            
            # Send response
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(response).encode('utf-8'))
            
        except Exception as e:
            logger.error(f"Error processing admission review: {str(e)}")
            self.send_error_response(str(e))
    
    def mutate_resource(self, admission_review):
        """Process admission review and return mutation response"""
        request = admission_review.get('request', {})
        uid = request.get('uid')
        namespace = request.get('namespace', '')
        kind = request.get('kind', {}).get('kind', '')
        name = request.get('name', 'unknown')
        obj = request.get('object', {})
        
        logger.info(f"Processing {kind}/{name} in namespace: {namespace}")
        
        # Check if namespace should be excluded
        if namespace in EXCLUDED_NAMESPACES:
            logger.info(f"Skipping mutation for {kind}/{name} - namespace {namespace} is excluded")
            return self.create_admission_response(uid, allowed=True, patches=[])
        
        # Generate patches based on resource type
        patches = []
        
        if kind == 'Pod':
            patches = self.create_pod_patches(obj)
        elif kind == 'Deployment':
            patches = self.create_deployment_patches(obj)
        else:
            logger.info(f"No mutation needed for {kind} - not a Pod or Deployment")
        
        if patches:
            logger.info(f"Applying {len(patches)} patches to {kind}/{name}")
        else:
            logger.info(f"No patches needed for {kind}/{name}")
        
        return self.create_admission_response(uid, allowed=True, patches=patches)
    
    def create_pod_patches(self, pod_obj):
        """Create JSON patches for Pod objects"""
        patches = []
        spec = pod_obj.get('spec', {})
        
        # Check if runtimeClassName is already set
        if 'runtimeClassName' not in spec:
            patches.append({
                'op': 'add',
                'path': '/spec/runtimeClassName',
                'value': 'kata'
            })
            logger.info("Adding runtimeClassName: kata to Pod spec")
        elif spec.get('runtimeClassName') != 'kata':
            patches.append({
                'op': 'replace',
                'path': '/spec/runtimeClassName',
                'value': 'kata'
            })
            logger.info(f"Replacing runtimeClassName from {spec.get('runtimeClassName')} to kata")
        
        return patches
    
    def create_deployment_patches(self, deployment_obj):
        """Create JSON patches for Deployment objects"""
        patches = []
        
        # Navigate to the pod template spec
        template_spec = deployment_obj.get('spec', {}).get('template', {}).get('spec', {})
        
        # Check if runtimeClassName is already set in the pod template
        if 'runtimeClassName' not in template_spec:
            patches.append({
                'op': 'add',
                'path': '/spec/template/spec/runtimeClassName',
                'value': 'kata'
            })
            logger.info("Adding runtimeClassName: kata to Deployment pod template")
        elif template_spec.get('runtimeClassName') != 'kata':
            patches.append({
                'op': 'replace',
                'path': '/spec/template/spec/runtimeClassName',
                'value': 'kata'
            })
            logger.info(f"Replacing runtimeClassName from {template_spec.get('runtimeClassName')} to kata")
        
        return patches
    
    def create_admission_response(self, uid, allowed=True, patches=None):
        """Create admission response with optional JSON patches"""
        response = {
            'apiVersion': 'admission.k8s.io/v1',
            'kind': 'AdmissionReview',
            'response': {
                'uid': uid,
                'allowed': allowed
            }
        }
        
        if patches:
            # Encode patches as base64
            patch_json = json.dumps(patches)
            patch_base64 = base64.b64encode(patch_json.encode('utf-8')).decode('utf-8')
            
            response['response']['patchType'] = 'JSONPatch'
            response['response']['patch'] = patch_base64
        
        return response
    
    def send_error_response(self, error_message):
        """Send error response"""
        error_response = {
            'apiVersion': 'admission.k8s.io/v1',
            'kind': 'AdmissionReview',
            'response': {
                'allowed': False,
                'status': {
                    'code': 500,
                    'message': error_message
                }
            }
        }
        
        self.send_response(500)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps(error_response).encode('utf-8'))
    
    def log_message(self, format, *args):
        """Override to use our logger instead of stderr"""
        logger.info(f"{self.address_string()} - {format % args}")

def create_ssl_context(cert_file, key_file):
    """Create SSL context for HTTPS server"""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert_file, key_file)
    return context

def run_server(port=8443, cert_file=None, key_file=None):
    """Run the admission webhook server"""
    server_address = ('', port)
    httpd = HTTPServer(server_address, AdmissionWebhookHandler)
    
    if cert_file and key_file:
        logger.info(f"Starting HTTPS admission webhook server on port {port}")
        ssl_context = create_ssl_context(cert_file, key_file)
        httpd.socket = ssl_context.wrap_socket(httpd.socket, server_side=True)
    else:
        logger.info(f"Starting HTTP admission webhook server on port {port}")
        logger.warning("Running without TLS - this should only be used for development!")
    
    logger.info("Webhook server ready to handle admission reviews")
    logger.info(f"Excluded namespaces: {', '.join(sorted(EXCLUDED_NAMESPACES))}")
    
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        logger.info("Shutting down webhook server")
        httpd.shutdown()

if __name__ == '__main__':
    import argparse
    
    parser = argparse.ArgumentParser(description='Kata Runtime Class Mutating Admission Webhook')
    parser.add_argument('--port', type=int, default=8443, help='Port to listen on (default: 8443)')
    parser.add_argument('--cert-file', help='TLS certificate file path')
    parser.add_argument('--key-file', help='TLS private key file path')
    parser.add_argument('--insecure', action='store_true', help='Run without TLS (development only)')
    
    args = parser.parse_args()
    
    if not args.insecure and (not args.cert_file or not args.key_file):
        logger.error("TLS certificate and key files are required unless --insecure is specified")
        sys.exit(1)
    
    run_server(
        port=args.port,
        cert_file=args.cert_file if not args.insecure else None,
        key_file=args.key_file if not args.insecure else None
    )
